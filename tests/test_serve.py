"""bid-judge serve: 공고번호 검사, health, 잘못된 실행 요청 거절, 출력에서 키 지우기. 모델과 나라장터를 부르지 않는다."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from bid_judge import serve


def test_valid_notice():
    assert serve.valid_notice("R26BK01723365")
    assert serve.valid_notice("20240512345")
    for bad in ["", "r26bk01723365", "R26 BK01723365", "../etc/passwd", "R26BK01723365;ls", "R26BK-01", "A" * 25, None, 123]:
        assert not serve.valid_notice(bad), bad


def test_scrub_hides_keys():
    line = "GET https://apis.data.go.kr/x?serviceKey=abcDEF123456&numOfRows=10 failed; key sk-proj-abcdefghijkl"
    out = serve.scrub(line, ["abcDEF123456"])
    assert "abcDEF123456" not in out and "sk-proj-abcdefghijkl" not in out
    assert "numOfRows=10" in out


class NoRun(serve.Runner):
    """실행을 시작하지 않는 대역. 거절 경로만 본다."""

    def start(self, no):
        raise AssertionError("검사에서 걸러야 할 요청이 실행까지 왔다")


@pytest.fixture
def base():
    srv = serve.make_server("127.0.0.1", 0, NoRun())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    return e.value.code, json.loads(e.value.read())


def test_health(base):
    h = json.load(urllib.request.urlopen(base + "/api/health"))
    assert h == {"ok": True, "sample": "R26BK01723365", "busy": False, "max_usd": serve.MAX_USD,
                 "backend": "claude", "needs_password": False, "left_today": None}
    assert not any("key" in k.lower() for k in h)


def test_run_rejects_bad_notice(base):
    for bad in ["../x", "r26bk01723365", "R26BK 01723365", ""]:
        code, body = post(base + "/api/run", {"notice": bad})
        assert code == 400 and "공고번호" in body["error"]


def test_unknown_run_is_404(base):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/api/run/nope")
    assert e.value.code == 404


def _post(url, body):
    req = urllib.request.Request(url + "/api/run", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _start(runner, password=None):
    srv = serve.make_server("127.0.0.1", 0, runner, password)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_password_required():
    srv, url = _start(NoRun(), password="pw-123")
    try:
        with urllib.request.urlopen(url + "/api/health") as r:
            h = json.loads(r.read())
        assert h["needs_password"] is True and "pw-123" not in json.dumps(h)
        assert _post(url, {"notice": "R26BK01723365"})[0] == 401
        assert _post(url, {"notice": "R26BK01723365", "password": "wrong"})[0] == 401
    finally:
        srv.shutdown(); srv.server_close()


def test_daily_limit_and_backend():
    runner = serve.Runner("openai", daily_limit=0)
    assert runner.max_usd == serve.MAX_USD_ALL_OPENAI
    srv, url = _start(runner)
    try:
        code, body = _post(url, {"notice": "R26BK01723365"})
        assert code == 429 and "오늘" in body["error"]
    finally:
        srv.shutdown(); srv.server_close()
