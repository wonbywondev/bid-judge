"""나라장터 IT 물품 공고 판정 도구. 단계: collect → docs → units → select → judge → confidence → report (cli.py가 잇는다)."""
from pathlib import Path

# 저장소에서 편집 설치로 쓰는 도구라 저장소 뿌리를 패키지 자리에서 센다(src/bid_judge/ 의 두 단계 위)
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw"
RUNS = ROOT / "data/runs"
