"""bid-judge serve: docs/를 그대로 보여 주고, 시연 페이지(/demo.html)의 '실행하기'가 부르는 API를 연다.

- GET  /api/health          → {"ok": true, "sample": 샘플 공고번호, "busy": 실행 중인지, "max_usd": 상한}
- POST /api/run {"notice"}  → 공고 한 건을 받고(없으면 collect) 판정한다. 한 번에 한 실행만 받는다.
- GET  /api/run/<id>        → 단계, 걸린 초, 끝나면 시연 페이지가 그리는 모양의 결과(이름을 가림)

키는 하위 명령(collect, run)이 서버의 .env에서 읽는다. 이 서버는 키를 응답에 싣지 않고,
하위 명령의 출력에 키 값이나 키가 붙은 주소가 섞여 나와도 지우고 넘긴다.
"""
import datetime as dt
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from dotenv import dotenv_values

from . import RAW, ROOT, RUNS, view

DOCS = ROOT / "docs"
SAMPLE = "R26BK01723365"
MAX_USD = 0.3  # 시연 한 번의 OpenAI 추정 비용 상한. 이전 실행은 0.034달러였다(2026-12-14)
# ①③까지 OpenAI로 돌리면(공개 서버, 2026-12-14 성일 결정 bj-261214-124) Claude 몫 약 0.22달러 상당이 OpenAI로 옮겨 온다
MAX_USD_ALL_OPENAI = 0.6
# 공고번호는 영문 대문자와 숫자만 받는다: 하위 명령 인자와 폴더 이름에 그대로 들어가기 때문이다
NOTICE_RE = re.compile(r"[A-Z0-9]{6,24}")
STAGE_OF = {"docs": "extract", "units": "extract", "read": "extract", "select": "extract",
            "judge_qual": "judge_qual", "judge_toxic": "judge_toxic", "decide": "check", "confidence": "check"}


def valid_notice(s):
    return isinstance(s, str) and NOTICE_RE.fullmatch(s) is not None


def _secrets():
    vals = [v for v in dotenv_values(ROOT / ".env").values() if v and len(v) >= 8]
    vals += [v for k, v in os.environ.items() if v and len(v) >= 8 and re.search(r"KEY|TOKEN|SECRET", k)]
    return vals


def scrub(line, secrets=()):
    """하위 명령 출력 한 줄에서 키 값과 키가 붙은 주소 인자를 지운다."""
    for v in secrets:
        line = line.replace(v, "***")
    line = re.sub(r"(?i)((?:service)?key|token|api[_-]?key)=[^&\s'\"]+", r"\1=***", line)
    return re.sub(r"sk-[A-Za-z0-9_-]{8,}", "sk-***", line)


def reason(lines, step):
    """실패를 한 줄로 줄인다."""
    text = "\n".join(lines)
    if "DATA_GO_KR_KEY" in text:
        return "공공데이터포털 키(DATA_GO_KR_KEY)가 서버의 .env에 없습니다."
    if "OPENAI_API_KEY" in text:
        return "OpenAI 키(OPENAI_API_KEY)가 서버의 .env에 없습니다."
    if "멈춤" in text:
        return f"비용 상한 {MAX_USD}달러에 닿아 멈췄습니다."
    if step == "collect":
        return "나라장터에서 이 공고를 받지 못했습니다(공고번호를 확인해 주세요). " + (lines[-1][:160] if lines else "")
    last = next((l for l in reversed(lines) if l.strip() and not l.startswith("@stage")), "")
    return (last.split("오류", 1)[-1].strip() if "오류" in last else last)[:200] or "알 수 없는 이유로 끝났습니다."


class Job:
    def __init__(self, no):
        self.id = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.no = no
        self.out = RUNS / f"serve-{self.id}"
        self.t0 = time.time()
        self.status, self.stage, self.stages = "running", None, {}
        self.log, self.error, self.result, self.ended = [], None, None, None

    def mark(self, name):
        if name == self.stage:
            return
        now = round(time.time() - self.t0, 1)
        if self.stage:
            self.stages[self.stage]["end"] = now
        self.stage = name
        if name:
            self.stages.setdefault(name, {"start": now, "end": None})

    def snapshot(self):
        el = (self.ended or time.time()) - self.t0
        return {"id": self.id, "notice": self.no, "status": self.status, "stage": self.stage, "stages": self.stages,
                "elapsed": round(el, 1), "error": self.error, "log": self.log[-30:], "out": str(self.out.relative_to(ROOT)),
                "result": self.result}


class Runner:
    """한 번에 한 실행만 돌린다."""

    def __init__(self, backend="claude", daily_limit=None):
        self.lock = threading.Lock()
        self.jobs, self.current = {}, None
        self.backend, self.daily_limit = backend, daily_limit
        self.max_usd = MAX_USD_ALL_OPENAI if backend == "openai" else MAX_USD
        self.day, self.count = None, 0

    def left_today(self):
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
        if self.day != today:
            self.day, self.count = today, 0
        return None if self.daily_limit is None else max(self.daily_limit - self.count, 0)

    def busy(self):
        return self.current is not None and self.current.status == "running"

    def start(self, no):
        with self.lock:
            if self.busy():
                return None
            if self.left_today() == 0:
                return "limit"
            self.count += 1
            job = Job(no)
            self.jobs[job.id] = self.current = job
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return job

    def _cmd(self, job, step, args):
        secrets = _secrets()
        cmd = [sys.executable, "-c", "import sys; from bid_judge.cli import main; sys.exit(main())", *args]
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             env={**os.environ, "PYTHONUNBUFFERED": "1"})
        lines = []
        for raw in p.stdout:
            line = scrub(raw.rstrip("\n"), secrets).replace(str(ROOT) + "/", "")
            if line.startswith("@stage "):
                job.mark(STAGE_OF.get(line.split()[1], job.stage))
                continue
            lines.append(line)
            job.log.append(line)
        return p.wait(), lines

    def _run(self, job):
        try:
            if not any(RAW.glob(f"{job.no}-*/meta.json")):
                job.mark("collect")
                rc, lines = self._cmd(job, "collect", ["collect", job.no])
                if rc or not any(RAW.glob(f"{job.no}-*/meta.json")):
                    raise RuntimeError(reason(lines, "collect"))
            job.mark("extract")
            rc, lines = self._cmd(job, "run", ["run", job.no, "--backend", self.backend, "--toxic-backend", "openai",
                                              "--decide", "--max-usd", str(self.max_usd), "--out", str(job.out), "--progress"])
            res, comp = job.out / job.no / "result.json", job.out / job.no / "company.json"
            if rc or not res.exists():
                raise RuntimeError(reason(lines, "run"))
            r, c = json.loads(res.read_text()), json.loads(comp.read_text())
            sets_p = ROOT / "data/sets.json"
            sets = json.loads(sets_p.read_text()) if sets_p.exists() else {}
            mask = view.Masker([r["notice"].get("org")])
            job.result = view.notice_view(r, c, mask, view.answers_for(job.no, r, sets, ROOT), sets.get("primary", []))
            job.mark(None)
            job.status = "done"
        except Exception as e:  # noqa: BLE001  실패 이유를 화면에 한 줄로 보인다
            job.mark(None)
            job.error = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            job.status = "error"
        finally:
            job.ended = time.time()


class Handler(SimpleHTTPRequestHandler):
    runner = None
    password = None

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            return self._json(200, {"ok": True, "sample": SAMPLE, "busy": self.runner.busy(), "max_usd": self.runner.max_usd,
                                    "backend": self.runner.backend, "needs_password": bool(self.password),
                                    "left_today": self.runner.left_today()})
        if path.startswith("/api/run/"):
            job = self.runner.jobs.get(path.rsplit("/", 1)[-1])
            return self._json(200, job.snapshot()) if job else self._json(404, {"error": "그런 실행이 없습니다."})
        if path.startswith("/api/"):
            return self._json(404, {"error": "없는 주소입니다."})
        return super().do_GET()

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/run":
            return self._json(404, {"error": "없는 주소입니다."})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2000:
            return self._json(413, {"error": "요청이 너무 깁니다."})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            no, pw = body.get("notice"), body.get("password") or ""
        except (ValueError, AttributeError):
            return self._json(400, {"error": "JSON으로 보내 주세요."})
        # 공개 서버에서는 실행마다 돈이 들어서, 제출 메시지로 받은 암호가 있어야 돌린다
        if self.password and not hmac.compare_digest(str(pw).encode(), self.password.encode()):
            return self._json(401, {"error": "암호가 맞지 않습니다."})
        if not valid_notice(no):
            return self._json(400, {"error": "공고번호는 영문 대문자와 숫자 6~24자입니다(예: R26BK01723365)."})
        job = self.runner.start(no)
        if job == "limit":
            return self._json(429, {"error": "오늘 실행할 수 있는 수를 다 썼습니다. 내일 다시 눌러 주세요."})
        if not job:
            return self._json(409, {"error": "다른 실행이 진행 중입니다. 끝난 뒤 다시 눌러 주세요."})
        return self._json(202, {"id": job.id})

    def log_message(self, fmt, *args):
        if "/api/run/" not in (args[0] if args else ""):  # 1초마다 묻는 줄은 찍지 않는다
            sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))


def make_server(host="127.0.0.1", port=8765, runner=None, password=None):
    handler = type("BoundHandler", (Handler,), {"runner": runner or Runner(), "password": password})
    return ThreadingHTTPServer((host, port), partial(handler, directory=str(DOCS)))


def serve(host="127.0.0.1", port=8765, backend="claude", password_env=None, daily_limit=None):
    password = None
    if password_env:
        password = os.environ.get(password_env) or dotenv_values(ROOT / ".env").get(password_env)
        if not password:
            print(f"{password_env}가 환경 변수에도 .env에도 없습니다.", file=sys.stderr)
            return 2
    srv = make_server(host, port, Runner(backend, daily_limit), password)
    print(f"http://{host}:{srv.server_address[1]}/demo.html  (끄려면 Ctrl+C)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
