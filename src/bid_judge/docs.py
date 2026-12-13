"""공고 하나의 첨부를 문서 목록으로 만든다. zip은 data/raw/_extracted/ 아래 새 폴더에 풀고, 파일마다 종류를 이름으로 가른 뒤,
같은 문서가 HWPX·HWP·PDF로 겹치면 하나만 쓴다.
Doc = {name, path, fmt, kind, key, use, why, dup_of}"""
import re
import unicodedata
import zipfile
from pathlib import Path

from . import RAW

EXTRACTED = RAW / "_extracted"


# 출처: research/2026-12-12-selector/docs.py
READABLE = {"hwpx", "hwp", "pdf", "xlsx", "xls"}
# 같은 문서가 여러 형식이면 칸 자리가 파일에 그대로 있는 형식을 쓴다(research/2026-12-12-table-parser.md 1절)
RANK = {"hwpx": 0, "hwp": 1, "xlsx": 1, "xls": 1, "pdf": 2}
# 종류 낱말. 한국어 문서 이름은 끝 낱말이 문서의 뜻을 정하므로('입찰사양서 양식'은 양식, '구매서식_규격서'는 규격서) 가장 뒤에 나온 낱말의 종류를 고른다.
KINDS = [
    ("고시·법령·세부기준", r"고시(?!이상|미만|금액)|예규|법령|법률|시행령|시행규칙|세부기준|집행기준|결정기준|일반조건|특별유의서|행동규범|배점한도|계약이행능력심사|지침|운용요령"),
    ("서식·양식", r"서식|양식|서약서|이행각서|각서|신청서|응찰서|입찰서(?!류)|동의서|확인서|위임장|확약서|견적서"),
    ("제안요청서·과업지시서", r"제안\s*요청|과업\s*지시|과업\s*내용|RFP"),
    ("규격서", r"규격|사양|시방|물품내역|물품\s*내역|명세|구입내역|용도설명"),
    ("공고문", r"공고|공문"),
    # '단일규격구매사유서'가 '규격'으로 규격서가 되지 않게, 사유서·산출 자료·도면은 기타로 끝낸다
    ("기타", r"사유서|산출근거|산출내역|원가계산|도면"),
]
# 기관 공통 규정은 이 공고만의 내용이 아니고 글이 길어 단위에서 뺀다(뺀 문서 목록에 남긴다).
DROP_KINDS = {"고시·법령·세부기준": "기관 공통 규정(이 공고만의 문서가 아님)"}


# 출처: research/2026-12-12-selector/docs.py
def nfc(s):
    return unicodedata.normalize("NFC", s)


# 출처: research/2026-12-12-selector/docs.py
def _kind(stem):
    best, at = "기타", -1
    for kind, pat in KINDS:
        for m in re.finditer(pat, stem):
            if m.start() > at:
                best, at = kind, m.start()
    return best


# 출처: research/2026-12-12-selector/docs.py
def kind_of(name):
    """괄호 안은 세부 사항이라('입찰공고서(물품_적격심사_국가_고시이상_제조_1468)') 먼저 괄호를 뺀 이름으로 가르고, 안 되면 전체로 가른다.
    zip 안 폴더가 고시·법령이면(고시의 [별지] 서식) 그 안의 파일도 고시·법령이다."""
    parts = nfc(name).split("/")
    if any(_kind(re.sub(r"\([^()]*\)", "", d)) == "고시·법령·세부기준" for d in parts[1:-1]):
        return "고시·법령·세부기준"
    leaf = re.sub(r"\.[A-Za-z]{2,4}$", "", parts[-1])
    k = _kind(re.sub(r"\([^()]*\)", "", leaf))
    return k if k != "기타" else _kind(leaf)


# 출처: research/2026-12-12-selector/docs.py
def key_of(name):
    """같은 문서인지 가르는 이름: 저장 순번(01_), 붙임 번호, 확장자(.hwp.pdf처럼 둘일 수 있음), 공백을 뗀다."""
    s = nfc(Path(name).name)
    s = re.sub(r"^\d{1,3}_", "", s)
    while True:
        t = re.sub(r"\.(hwpx|hwp|pdf|xlsx|xls|xlsm|doc|docx|zip)$", "", s, flags=re.I)
        if t == s:
            break
        s = t
    # '붙임 1. 입찰공고서.hwp'와 '붙임 2. 입찰공고서.pdf'는 같은 문서였다(R26BK01781357)
    s = re.sub(r"^[\[(（【]?\s*붙임\s*\d*\s*[\])）】.]?\s*", "", s)
    s = re.sub(r"^\d{1,2}(-\d{1,2})?\s*[._]\s*", "", s)
    return re.sub(r"[\s_]+", "", s)


# 출처: research/2026-12-12-selector/docs.py
def sniff(path: Path):
    """확장자를 믿지 않는다(대구지방조달청 R26BK01755212는 HWP 5.x에 .hwpx가 붙어 있었다)."""
    ext = path.suffix.lower().lstrip(".")
    head = path.read_bytes()[:8]
    if head[:2] == b"PK":
        try:
            names = zipfile.ZipFile(path).namelist()
        except zipfile.BadZipFile:
            return None
        if any(n.startswith("Contents/") for n in names):
            return "hwpx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        return "zip"
    if head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return {"hwp": "hwp", "hwpx": "hwp", "xls": "xls"}.get(ext, ext or None)
    if head[:4] == b"%PDF":
        return "pdf"
    return ext or None


# 출처: research/2026-12-12-selector/docs.py
# ---- zip 풀기: 받은 파일은 믿을 수 없는 자료다 ----
MAX_TOTAL = 300 * 2**20
MAX_RATIO = 200


# 출처: research/2026-12-12-selector/docs.py
def _entry_name(info):
    name = info.filename
    if not info.flag_bits & 0x800:  # UTF-8 표시가 없으면 한국어 이름은 cp949다
        try:
            name = name.encode("cp437").decode("cp949")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return nfc(name)


# 출처: research/2026-12-12-selector/docs.py
def _safe_parts(name):
    parts = [p for p in re.split(r"[\\/]+", name) if p not in ("", ".", "..")]
    parts = [re.sub(r"^[A-Za-z]:", "", p) for p in parts]
    parts = [re.sub(r"[\x00-\x1f]", "", p).strip() for p in parts]
    return [p for p in parts if p and p not in (".", "..")]


# 출처: research/2026-12-12-selector/docs.py
def unzip(zpath: Path, dest: Path, log):
    """dest 아래에만 쓴다. 링크, __MACOSX, 지나치게 압축된 항목은 건너뛰고 log에 남긴다. 다시 부르면 그대로 쓴다."""
    done = dest / ".done"
    if done.exists():
        return
    dest.mkdir(parents=True, exist_ok=True)
    z = zipfile.ZipFile(zpath)
    total = 0
    for info in z.infolist():
        name = _entry_name(info)
        if info.is_dir():
            continue
        parts = _safe_parts(name)
        if not parts or parts[0] == "__MACOSX" or parts[-1].startswith("._"):
            log.append({"zip": zpath.name, "entry": name, "skip": "맥 부속 파일"})
            continue
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            log.append({"zip": zpath.name, "entry": name, "skip": "링크"})
            continue
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            log.append({"zip": zpath.name, "entry": name, "skip": "압축 비율이 너무 큼"})
            continue
        total += info.file_size
        if total > MAX_TOTAL:
            log.append({"zip": zpath.name, "entry": name, "skip": "풀 크기 상한 넘음"})
            break
        out = dest.joinpath(*parts)
        if dest.resolve() not in out.resolve().parents:
            log.append({"zip": zpath.name, "entry": name, "skip": "경로가 폴더 밖"})
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(z.read(info))
        out.chmod(0o644)
    done.write_text("")


# 출처: research/2026-12-12-selector/docs.py
def _walk(folder: Path, shown: str, ext_root: Path, log, depth=0):
    """(보이는 이름, 실제 경로) 목록. zip은 풀어서 안의 파일을 넣는다."""
    out = []
    for p in sorted(folder.iterdir(), key=lambda x: nfc(x.name)):
        if p.name in ("meta.json", ".done", "manifest.json", "dossier.md") or p.name.startswith("."):
            continue
        if p.is_dir():
            out += _walk(p, f"{shown}{nfc(p.name)}/", ext_root, log, depth)
            continue
        name = f"{shown}{nfc(p.name)}"
        if sniff(p) == "zip" and depth < 2:
            dest = ext_root / re.sub(r"[^\w가-힣.\-]+", "_", nfc(p.stem))[:80]
            unzip(p, dest, log)
            out.append((name, p, "zip"))
            out += _walk(dest, f"{name}/", dest, log, depth + 1)
        else:
            out.append((name, p, None))
    return out


# 출처: research/2026-12-12-selector/docs.py
def docs_in(folder: Path, ext_root: Path):
    log = []
    files = _walk(folder, "", ext_root, log)
    docs = []
    for name, path, is_zip in files:
        fmt = "zip" if is_zip else sniff(path)
        d = {"name": name, "path": str(path), "fmt": fmt, "kind": kind_of(name), "key": key_of(name),
             "use": True, "why": None, "dup_of": None}
        if fmt == "zip":
            d.update(use=False, why="압축 파일(안의 파일을 따로 셈)")
        elif fmt not in READABLE:
            d.update(use=False, why=f"읽지 못함({fmt or '형식 모름'})")
        elif d["kind"] in DROP_KINDS:
            d.update(use=False, why=DROP_KINDS[d["kind"]])
        docs.append(d)
    by_key = {}
    for d in docs:
        if d["fmt"] in RANK:
            by_key.setdefault(d["key"], []).append(d)
    for group in by_key.values():
        if len(group) < 2:
            continue
        keep = min(group, key=lambda d: (RANK[d["fmt"]], d["name"]))
        for d in group:
            if d is not keep and d["use"]:
                d.update(use=False, why=f"같은 문서의 {keep['fmt'].upper()}를 씀", dup_of=keep["name"])
    for e in log:
        docs.append({"name": f"{e['zip']}/{e['entry']}", "path": None, "fmt": None, "kind": "기타", "key": None,
                     "use": False, "why": f"풀지 않음({e['skip']})", "dup_of": None})
    return docs


def notice_folder(no):
    """data/raw/<공고번호>-<차수>/. 차수가 여럿이면 가장 큰 차수(마지막 공고)를 쓴다."""
    found = sorted(p for p in RAW.glob(f"{no}-*") if p.is_dir())
    if not found:
        raise FileNotFoundError(f"{RAW}/{no}-<차수>/ 가 없다. 먼저 bid-judge collect {no}")
    return found[-1]


# 출처: research/2026-12-12-selector/docs.py (notice_docs, 폴더 찾기만 바꿈)
def notice_docs(no, folder=None):
    folder = folder or notice_folder(no)
    return docs_in(folder, EXTRACTED / no)
