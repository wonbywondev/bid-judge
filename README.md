# bid-judge: 나라장터 IT 장비 입찰 공고 판정 도구

**과제 제출 페이지: <https://wonbywondev.github.io/bid-judge/>** (시연 화면, 결과 보고서, 과제 2·3 문서)

공고번호를 넣으면 공고문과 규격서를 내려받아 읽고 네 가지를 냅니다.

만들면서 지킨 방향은 하나입니다. 회사 GPU가 넉넉하지 않다고 보고, 글을 쓰지 않고 확률만 내는 작은 판정 모델을 쓸 수 있는 곳까지 최대한 씁니다. 원문 근거 인용처럼 판정 모델이 할 수 없거나 아직 덜 맞히는 일만 LLM에 맡겼습니다. 지금 판정 모델은 ④ 재검토 신호를 맡고, 단계마다 판정 모델을 시험한 결과는 [판정 모델 부록](docs/judge-model.md)에 있습니다.

1. **참가자격 9개 항목**: 규모 제한, 직접생산확인, 제조·공급, 지역, 실적, 인증, 기타 자격, 공동수급, 제조사 확약서. 항목마다 원문 인용이 붙습니다.
2. **특정 제조사·모델에 유리한 조항(독소조항) 후보**: 12유형(T1~T12)으로 나누고, 원문 문장과 이유를 붙입니다.
3. **소기업 참여 판정**: 가능, 조건부, 불가, 사람 확인 가운데 하나와 근거 조건입니다. LLM 판정과 규칙 판정을 나란히 냅니다.
4. **신뢰도와 재검토**: 항목마다 잰 정확도와 판정 모델의 확률(그 공고에서 판정 모델이 고른 값, LLM이 낸 값에 준 확률, 둘이 같은지), 재검토 신호, 회사 형식의 `gate`(OK, PROVISIONAL, BLOCKED)입니다.

결과는 G2B Masters의 `documentSignals.legalAssessment`, `bidBlockingClauses` 형식으로도 나옵니다(`company.json`). 예시는 [`docs/examples/`](docs/examples/)에 있습니다. `R26BK01723365.company.json`은 `bidBlockingClauses.excluded`가 켜진 공고이고, `R26BK01730719.company.json`은 독소 후보가 많은 공고입니다.

결과와 한계는 [결과 보고서](docs/report.md)에, 회차 표와 다시 재는 방법은 [평가 문서](docs/eval.md)에 있습니다.

## 돌리기

준비물은 다음과 같습니다.

- Python 3.12와 [uv](https://docs.astral.sh/uv/). `uv sync`로 `.venv`를 만듭니다.
- `.env`에 `DATA_GO_KR_KEY`(공공데이터포털의 조달청 나라장터 입찰공고정보서비스 활용신청 키)와 `OPENAI_API_KEY`를 넣습니다.
- ①③ 기본 백엔드는 Claude Code CLI(`claude -p`)입니다. 로그인된 `claude` 명령이 있어야 합니다.

```bash
.venv/bin/bid-judge collect R26BK01723365                          # 나라장터 API 값과 첨부를 data/raw/에 받기
.venv/bin/bid-judge run R26BK01723365 --toxic-backend openai --decide   # 판정, 결과는 data/runs/<시각>/
.venv/bin/bid-judge export data/runs/<시각>                          # 모델을 다시 부르지 않고 인용 검사·신호를 다시 내고 company.json 쓰기
.venv/bin/bid-judge eval data/runs/<시각>                            # 정답(data/sets.json)과 대 보고 정확도·gate·시간·비용 표 내기
```

- 보고서의 30건은 `--backend claude --toxic-backend openai --decide`로 돌렸습니다. ①③은 Claude Sonnet 5.5, ②는 gpt-6.1-sol, ④의 판정 모델은 gpt-decision(gpt-6-luna)입니다.
- 자체 GPU 서버에서 돌릴 때는 `--backend local --base-url http://<서버>:8000/v1 --model <모델 이름>`을 씁니다. vLLM, LM Studio처럼 OpenAI 호환 주소를 내는 서버면 됩니다. 모델 호출은 `src/bid_judge/llm.py` 한 곳에 모았습니다.
- `--max-usd`는 OpenAI 백엔드의 한 번 실행 비용 상한입니다. 상한에 닿기 전에 멈춥니다.

시험은 `uv run --frozen --no-sync pytest tests -q`로 돌립니다.

## 결과 폴더

| 파일 | 내용 |
|---|---|
| `<공고번호>/result.json` | 항목 값과 인용, LLM 판정과 규칙 판정, 조건, 독소 후보, 재검토 신호, 인용 검사, 단계별 걸린 초와 토큰 |
| `<공고번호>/company.json` | 회사 항목 이름으로 바꾼 결과. 인용마다 `documentName`, `offset`, `length`, `quoteExact`(글자 그대로), `quoteCompat`(회사 `hasQuoteEvidence` 방식) |
| `<공고번호>/read.md` | 인용 검사에 쓴 읽기 글(원문 순서 그대로) |
| `<공고번호>/units.json` | 판정 단위(표는 행 하나가 단위 하나) |
| `run.json`, `summary.md` | 실행 기록과 요약. 달러는 실제로 낸 돈(`usd_paid`)과 공개 가격으로 셈한 추정(`usd_est`)을 나눠 적습니다 |

## 흐름과 코드

| 단계 | 파일 | 하는 일 |
|---|---|---|
| 받기 | `collect.py` | 공공데이터포털 API 값과 나라장터 첨부(GET). 첨부 순번이 끊길 수 있어 첫 422에서 멈추지 않습니다 |
| 글자 뽑기 | `docs.py`, `tables.py` | HWP·HWPX·PDF에서 글과 표를 뽑습니다. 읽지 못한 문서는 결과의 `unit_errors`에 남깁니다 |
| 구조와 단위 | `structure.py`, `units.py` | 제목 구조를 세우고, 표 행에는 머리글을 붙여 판정 단위를 만듭니다 |
| 고르기 | `select.py` | 참가자격 근거가 있을 만한 덩어리, 독소조항이 몰리는 구역(규격서 전체와 제안요청서의 장비·규격·조건 절) |
| 판정 | `judge.py`, `rules/` | ① 항목 채우기와 ③ 판정(LLM), 규칙 판정(코드), ② 독소 후보(LLM과 확약서 규칙), 인용 검사 |
| 신뢰도 | `confidence.py` | 항목마다 잰 정확도와 판정 모델 확률(`judge_model`), 재검토 신호 다섯 가지 |
| 회사 형식 | `company.py` | `company.json`과 `gate` |
| 모델 | `llm.py` | Claude, OpenAI, OpenAI 호환 로컬 서버를 같은 방식으로 부릅니다 |

판정 규칙과 독소 유형의 근거(법령, 감사·판결 사례)는 `src/bid_judge/rules/`에 있습니다.

## 지킨 원칙

- **정답은 도구 결과를 보기 전에 만든다.** 직접 만든 정답 10건은 도구 결과보다 먼저 만들고 해시로 고정했습니다(`data/gold-snapshots/`). 정답 입력 화면은 도구 결과 폴더를 읽지 않습니다.
- **근거 인용은 원문에 글자 그대로 있어야 한다.** 모든 인용을 코드로 원문과 대조하고(`judge.check_quotes`), 하나라도 없으면 `gate`를 BLOCKED로 둡니다.
- **시간과 비용은 잰 값만 쓴다.** 추정은 추정이라고 적습니다(`usd_est`).

## 데이터

- `data/notices.csv`: 고른 60건 목록과 고른 방법(`data/README.md`). 첨부 원본(`data/raw/`)은 저장소에 넣지 않았습니다.
- `data/gold/`, `data/gold-reviewed/`, `data/gold-snapshots/`: 직접 만든 정답 10건(처음 정답, 검토 반영 정답, 고정 사본).
- `data/reference-ai/`: 다른 AI 에이전트가 같은 판정 기준서로 만든 참고 답 30건(개발과 회귀 확인용, 독립된 정답이 아님).
- `data/results/20261214/`: 보고서 30건의 실행 결과 사본입니다. 공고 문서 전문은 넣지 않았고(읽기 글 `read.md`는 빼고, 판정 단위는 인용이 걸친 것만 남김), 전화번호와 메일 주소는 가렸습니다. `bid-judge eval data/results/20261214`가 보고서와 같은 숫자를 냅니다. 읽기 글이 없어 `export`는 이 사본으로 돌릴 수 없습니다. 사본은 `scripts/publish_runs.py`로 만듭니다.
- `data/sets.json`: 평가 묶음(개발용, 확인용, 추가, 직접 만든 정답)과 묶음마다 쓸 정답 폴더.
- `data/external/prespec_pairs.jsonl`: 사전규격 의견을 받아 발주기관이 규격을 고친 공고 51건(고치기 전 규격서와 고친 본공고). 독소조항의 바깥 정답입니다.

## 문서

과제 문서 셋(보고서, 과제 2, 과제 3)은 같은 내용을 HTML(`docs/*.html`, 첫 화면 `docs/index.html`)과 A4 PDF(`docs/*.pdf`)로도 냅니다. PDF 쪽수가 제출 분량입니다. 다시 만들 때는 `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run --no-project --with weasyprint --with markdown python -I scripts/build_docs.py`를 씁니다.

- [결과 보고서](docs/report.md) (과제 1)
- [평가](docs/eval.md): 회차 표, 틀린 사례, 다시 재는 명령
- [갈림길과 버린 안](docs/decisions.md)
- [독소조항 실사례 모음](docs/toxic-cases.md): 감사기관, 법원, 공정위, 언론이 문제 삼은 사례 114건과 사전규격 의견 정리. 기관·업체 이름은 갈래 이름으로 바꿈
- [사내 GPU를 이렇게 쓰자](docs/task2-gpu.md) (과제 2)
- [첫 유료 고객 10곳](docs/task3-sales.md) (과제 3)
