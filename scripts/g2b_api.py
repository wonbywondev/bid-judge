"""공공데이터포털 조달청 API를 부르는 공통 부분.

- 키는 프로젝트 .env의 DATA_GO_KR_KEY(또는 같은 이름의 환경 변수)에서 읽고, 어디에도 찍지 않는다.
- 부를 때마다 data/raw/_api/calls.jsonl에 날짜, 오퍼레이션, 결과 코드를 한 줄씩 남긴다.
  개발계정은 오퍼레이션마다 하루 1,000건이라 그날 쓴 수를 세려고 남긴다. 키와 전체 주소는 남기지 않는다.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

import httpx

PROJECT = Path(__file__).resolve().parent.parent
BID = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02"
AWARD = "https://apis.data.go.kr/1230000/as/ScsbidInfoService"
CALL_LOG = PROJECT / "data/raw/_api/calls.jsonl"
DAILY_LIMIT = 1000


class ApiError(RuntimeError):
    pass


def load_key() -> str:
    key = os.environ.get("DATA_GO_KR_KEY")
    env = PROJECT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATA_GO_KR_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        sys.exit("DATA_GO_KR_KEY가 .env에 없습니다.")
    # 포털은 인코딩된 키와 풀린 키를 함께 준다. httpx가 다시 인코딩하므로 풀린 꼴로 맞춘다.
    return unquote(key) if "%" in key else key


def used_today(op: str) -> int:
    if not CALL_LOG.exists():
        return 0
    today = datetime.now().strftime("%Y-%m-%d")
    n = 0
    for line in CALL_LOG.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("date") == today and row.get("op") == op:
            n += 1
    return n


def items_of(body: dict) -> list[dict]:
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    return [items] if isinstance(items, dict) else list(items)


class Client:
    def __init__(self, sleep: float = 1.0, reserve: int = 50):
        self.key = load_key()
        self.sleep = sleep
        # 한도를 끝까지 쓰면 같은 날 다시 돌릴 여유가 없어 조금 남긴다.
        self.reserve = reserve
        self.http = httpx.Client(timeout=httpx.Timeout(90.0, connect=15.0))
        self._last = 0.0
        self._count: dict[str, int] = {}
        CALL_LOG.parent.mkdir(parents=True, exist_ok=True)

    def close(self):
        self.http.close()

    def get(self, base: str, op: str, params: dict) -> dict:
        if op not in self._count:
            self._count[op] = used_today(op)
        if self._count[op] >= DAILY_LIMIT - self.reserve:
            raise ApiError(f"{op}: 오늘 {self._count[op]}건을 써서 멈춤(한도 {DAILY_LIMIT})")
        wait = self.sleep - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        q = {"serviceKey": self.key, "type": "json", **params}
        status, code, data, gateway_msg = None, None, None, None
        for attempt in range(3):
            try:
                r = self.http.get(f"{base}/{op}", params=q)
                status = r.status_code
            except httpx.HTTPError as e:
                # 키가 섞일 수 있는 예외 글은 옮기지 않고 종류만 남긴다.
                code = type(e).__name__
                time.sleep(3 * (attempt + 1))
                continue
            try:
                data = r.json()
                break
            except ValueError:
                # 키 등록 문제는 type=json이어도 XML로 온다. 되풀이해도 같으므로 바로 멈춘다.
                m = re.search(r"<returnReasonCode>(\w+)</returnReasonCode>", r.text)
                a = re.search(r"<returnAuthMsg>([^<]*)</returnAuthMsg>", r.text)
                code = m.group(1) if m else "non-json"
                gateway_msg = (a.group(1) if a else r.text[:120]).replace(self.key, "<key>")
                break
        self._last = time.monotonic()
        self._count[op] += 1
        if data is not None:
            if "response" in data:
                code = data["response"]["header"].get("resultCode")
            else:
                hdr = data.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader", {})
                code = hdr.get("returnReasonCode") or "gateway"
        log = {"date": datetime.now().strftime("%Y-%m-%d"), "at": datetime.now().strftime("%H:%M:%S"),
               "op": op, "http": status, "code": code,
               "params": {k: v for k, v in params.items() if k.lower() != "servicekey"}}
        with CALL_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(log, ensure_ascii=False) + "\n")
        if data is None:
            raise ApiError(f"{op}: 응답을 읽지 못함 ({code}, HTTP {status}) {gateway_msg or ''}")
        if "response" not in data:
            hdr = data.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader", {})
            raise ApiError(f"{op}: API 거부 {hdr.get('errMsg')} / {hdr.get('returnAuthMsg')} / {hdr.get('returnReasonCode')}")
        head = data["response"]["header"]
        # 03(데이터 없음)은 오류가 아니라 빈 결과다. 개찰 전이거나 제한이 없는 공고에서 온다.
        if head.get("resultCode") not in ("00", "0", "03"):
            raise ApiError(f"{op}: {head.get('resultCode')} {head.get('resultMsg')}")
        return data

    def used(self) -> dict[str, int]:
        return dict(self._count)
