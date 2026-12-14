"""모델 호출을 한 곳에 모은다. 백엔드를 바꿔 끼워 같은 판정 코드로 Claude, OpenAI, 로컬 모델을 비교한다(과제 2).
  openai  Responses API + json_schema(strict)
  claude  claude -p(구독). 실제로 낸 돈은 0이고, claude -p가 공개 가격으로 셈한 값을 추정 달러로 적는다
  local   OpenAI 호환 서버(vLLM, LM Studio 등). base_url과 모델 이름만 다르다
돌려주는 usage = {model, input_tokens, output_tokens, usd_est, usd_note}. 키는 .env에서 부를 때만 읽고 어디에도 적지 않는다."""
import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass

import httpx
from dotenv import dotenv_values

from . import ROOT

# 출처: research/2026-12-12-selector/api.py
# 가격은 달러/100만 토큰: gpt-decision(gpt-6-luna) 입력 0.10, gpt-6.1-sol 입력 2·출력 10(2026-12-12 확인)
PRICE = {"gpt-6-luna": (0.10, 0.0), "gpt-6.1-sol": (2.0, 10.0)}
DECIDE_MODEL = "gpt-6-luna"
LLM_MODEL = "gpt-6.1-sol"
CLAUDE_MODEL = "claude-sonnet-5-5"
CLAUDE_SYSTEM = "너는 공공조달 입찰 공고를 판정하는 판정기다. 주어진 JSON 스키마대로만 답한다."

LOCAL_URL = "http://localhost:8000/v1"
DEFAULT_MODEL = {"openai": LLM_MODEL, "claude": CLAUDE_MODEL, "local": None}

_client = httpx.Client(timeout=600)


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Backend:
    kind: str  # openai | claude | local
    model: str
    base_url: str | None = None
    max_usd: float | None = None  # 유료 백엔드(openai)의 이번 실행 추정 달러 상한
    spent_usd: float = 0.0

    @classmethod
    def make(cls, kind, model=None, base_url=None, max_usd=None):
        model = model or DEFAULT_MODEL[kind] or os.environ.get("BID_JUDGE_LOCAL_MODEL")
        if not model:
            raise ValueError("local 백엔드는 --model(또는 BID_JUDGE_LOCAL_MODEL)로 서버의 모델 이름을 준다")
        return cls(kind, model, base_url or (os.environ.get("BID_JUDGE_LOCAL_URL", LOCAL_URL) if kind == "local" else None),
                   max_usd)


def _openai_key():
    # 불러올 때가 아니라 부를 때 읽는다: research run3.py는 불러오기만 해도 키를 읽어 키 없는 단계까지 막았다
    key = os.environ.get("OPENAI_API_KEY") or dotenv_values(ROOT / ".env").get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY가 환경 변수나 .env에 없다")
    return key


# 출처: research/2026-12-12-selector/api.py (_post, 키를 인자로 받게 바꿈)
def _post(url, body, key, tries=6):
    for k in range(tries):
        r = _client.post(url, json=body, headers={"Authorization": f"Bearer {key}"} if key else {})
        if r.status_code == 200:
            return r.json()
        if r.status_code == 429 and "insufficient_quota" in r.text:
            # 계정 잔액이 떨어지면 기다려도 풀리지 않는다. 공고마다 오류를 쌓지 말고 실행 전체를 멈춘다(2026-12-13 sel-D0-C1 17건 오류)
            raise BudgetExceeded("OpenAI 계정 잔액 없음(insufficient_quota)")
        if k < tries - 1 and (r.status_code == 429 or r.status_code >= 500):
            time.sleep(3 * (k + 1))
            continue
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
    raise RuntimeError("재시도를 모두 썼다")


def _price_usd(model, in_tok, out_tok):
    pin, pout = PRICE.get(model, (None, None))
    return None if pin is None else in_tok * pin / 1e6 + out_tok * pout / 1e6


def call(backend: Backend, prompt, schema, name="out"):
    """JSON 스키마대로 답을 받는다. 돌려주는 것: (파싱한 답, 걸린 초, usage)."""
    if backend.kind == "openai":
        if backend.max_usd is not None and backend.spent_usd >= backend.max_usd:
            raise BudgetExceeded(f"이번 실행 추정 {backend.spent_usd:.3f}달러: 상한 {backend.max_usd}달러에 닿아 멈춘다")
        out, sec, usage = _openai(backend, prompt, schema, name)
        backend.spent_usd += usage["usd_est"] or 0.0
        return out, sec, usage
    if backend.kind == "claude":
        try:
            return _claude(backend, prompt, schema)
        except RuntimeError:
            # 2026-12-14 30건 실행에서 1건이 결과 없이 실패했고 같은 입력으로 다시 부르니 됐다. 한 번만 다시 부른다
            return _claude(backend, prompt, schema)
    if backend.kind == "local":
        return _local(backend, prompt, schema, name)
    raise ValueError(backend.kind)


# 출처: research/2026-12-12-selector/api.py (llm, 장부 대신 usage를 돌려주게 바꿈)
def _openai(backend, prompt, schema, name):
    t = time.time()
    j = _post("https://api.openai.com/v1/responses",
              {"model": backend.model, "input": prompt,
               "text": {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}},
              _openai_key())
    sec = time.time() - t
    u = j.get("usage") or {}
    in_tok, out_tok = u.get("input_tokens", 0), u.get("output_tokens", 0)
    out = next(c["text"] for o in j["output"] if o.get("type") == "message" for c in o["content"] if c.get("type") == "output_text")
    return json.loads(out), sec, {"model": backend.model, "input_tokens": in_tok, "output_tokens": out_tok,
                                  "cached_tokens": (u.get("input_tokens_details") or {}).get("cached_tokens", 0),
                                  "usd_est": _price_usd(backend.model, in_tok, out_tok),
                                  "usd_note": "추정: 응답의 토큰 수에 공개 가격(llm.PRICE)을 곱한 값"}


# 출처: research/2026-12-12-selector/api.py (claude_llm, 장부 대신 usage를 돌려주게 바꿈)
def _claude(backend, prompt, schema):
    """Anthropic API 키가 없어 claude -p(성일 구독)를 부른다. 사용자 지침·훅·도구·MCP가 판정기 입력에 끼지 않게
    빈 폴더에서 설정을 끄고 부른다(research 시험: 시스템 글 1,568토큰만 들어감)."""
    cwd = tempfile.mkdtemp(prefix="bj-claude-")
    cmd = ["claude", "-p", "--model", backend.model, "--output-format", "json", "--tools", "", "--strict-mcp-config",
           "--setting-sources", "project", "--no-session-persistence", "--system-prompt", CLAUDE_SYSTEM,
           "--json-schema", json.dumps(schema, ensure_ascii=False)]
    t = time.time()
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=1200)
    sec = time.time() - t
    try:
        j = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude -p 출력이 JSON이 아님(종료 {p.returncode}): {p.stdout[:200]} {p.stderr[:200]}")
    if j.get("is_error") or not isinstance(j.get("structured_output"), dict):
        raise RuntimeError(f"claude -p 실패: {str(j.get('result'))[:300]}")
    u = j.get("usage") or {}
    in_tok = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
    return j["structured_output"], sec, {
        "model": f"{backend.model}@claude-p", "input_tokens": in_tok, "output_tokens": u.get("output_tokens", 0),
        "cached_tokens": u.get("cache_read_input_tokens", 0),
        "thinking_tokens": (u.get("output_tokens_details") or {}).get("thinking_tokens", 0),
        "usd_paid": 0.0, "usd_est": j.get("total_cost_usd"),
        "usd_note": "구독 안에서 돎(실제로 낸 돈 0). usd_est는 claude -p가 공개 가격으로 셈한 추정"}


def _local(backend, prompt, schema, name):
    """로컬 서버는 Responses API를 다 갖추지 않은 것이 많아(mlx_lm.server 등) 가장 널리 맞는 chat.completions로 부른다."""
    t = time.time()
    j = _post(f"{backend.base_url.rstrip('/')}/chat/completions",
              {"model": backend.model, "messages": [{"role": "user", "content": prompt}],
               "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}}},
              os.environ.get("BID_JUDGE_LOCAL_KEY"))
    sec = time.time() - t
    u = j.get("usage") or {}
    return json.loads(j["choices"][0]["message"]["content"]), sec, {
        "model": f"{backend.model}@local", "input_tokens": u.get("prompt_tokens", 0),
        "output_tokens": u.get("completion_tokens", 0), "usd_paid": 0.0, "usd_est": 0.0,
        "usd_note": "로컬 서버: API 비용 없음(전기·장비 값은 셈하지 않음)"}


# 출처: research/2026-12-12-selector/api.py (decide, 장부 대신 usage를 돌려주게 바꿈). judge.decide_check(④ 재검토 신호)가 쓴다.
# OpenAI 주소로 고정이라 --backend local로 바꿔 끼우지 않는다. 사내 GPU의 kanana로 바꾸는 것은 과제 2의 제안이다
def decide(state, questions):
    """gpt-decision. questions = {이름: {"type": "choice", "instructions": …, "criteria": {값: 설명|None}} | {"type": "noul", …}}.
    돌려주는 것: ({이름: {"choice", "probabilities"} | {"noul"} | {"raw"}}, usage)."""
    qs = []
    for n, q in questions.items():
        if q["type"] == "choice":
            qs.append({"type": "choice", "name": n, "instructions": q["instructions"],
                       "choices": [{"value": k, "description": d} if d else {"value": k} for k, d in q["criteria"].items()]})
        else:
            qs.append({"type": "predicate", "name": n, "instructions": q["instructions"]})
    body = {"model": DECIDE_MODEL, "input": [{"role": "user", "content": [{"type": "input_text", "text": state}]}], "questions": qs}
    t = time.time()
    j = _post("https://api.openai.com/v1/decisions", body, _openai_key())
    u = j.get("usage") or {}
    in_tok = u.get("input_tokens", 0)
    usage = {"model": DECIDE_MODEL, "input_tokens": in_tok, "output_tokens": 0, "seconds": time.time() - t,
             "usd_est": _price_usd(DECIDE_MODEL, in_tok, 0), "usd_note": "추정: 입력 토큰에 공개 가격을 곱한 값"}
    ans = {}
    for a in j["answers"]:
        if a["type"] == "choice" and "choice" in a:
            ans[a["name"]] = {"choice": a["choice"], "probabilities": {p["value"]: p["probability"] for p in a["probabilities"]}}
        elif a["type"] == "predicate" and "probability" in a:
            ans[a["name"]] = {"noul": a["probability"]}
        else:
            ans[a["name"]] = {"raw": a}
    return ans, usage
