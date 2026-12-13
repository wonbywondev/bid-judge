"""HWPX·HWP·PDF·XLSX·XLS의 표를 같은 칸 목록으로 바꾸고, 한 코드로 행 단위로 편다.
출처: research/2026-12-12-selector/tables.py (머리의 import만 패키지에 맞게 바꾸고 나머지는 그대로 옮겼다).
방법은 research/2026-12-12-table-parser.md 1~2절의 추천을 따른다.
  HWPX  zip 속 XML(hp:tbl, hp:tc의 cellAddr·cellSpan)
  HWP   unhwp JSON의 Table(rowspan·colspan만 있어 격자를 채워 칸 자리를 정함)
  PDF   PyMuPDF find_tables(덮인 자리 None과 칸 상자 끝으로 병합 크기를 셈)
  XLSX·XLS  openpyxl·xlrd(합친 칸 범위)
HWPX·HWP는 c3(structure.items_of3)와 같은 순서로 문단을 걷는다. 그래서 문단 i가 c3의 줄 i와 같고, 줄마다 어느 표·칸인지 안다.

data shape
  Cell  = {r, c, rs, cs, lines: [str], items: [c3 줄 번호]}
  Table = {t, fmt, frame(이 파서가 표로 치지 않음), c3frame(c3가 표로 치지 않음), parent: (t, cell) | None, page, bbox, sheet, cells: [Cell]}
  Pic   = {anchor: c3 줄 번호 | None, page, name, w, h, size, ctx}
  Parsed = {fmt, tables: [Table], pics: [Pic], paras: [{text, in_table(c3), mine(이 파서), ctx}] (HWPX·HWP만)}
  Row   = {t, r, title: bool, header: bool, cells: [{k, c, name, lines, inherited}]}"""
import difflib
import json
import re
import struct
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from . import structure as common
from .docs import sniff
from .structure import frame_table, _local as local


# 어떤 PDF는 띄어쓰기 글자를 U+0001 같은 제어 문자로 담는다(공고 R26BK01755212·R26BK01785952의 PDF 등). 그대로 두면 단위 글에 섞이고 HWP 판과 글이 달라진다
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def nfc(s):
    return CTRL.sub(" ", unicodedata.normalize("NFC", s))


# ---- 그림 크기: 그림 표는 OCR하지 않고 '사람 확인'으로 표시만 하므로 머리 바이트로 크기만 읽는다 ----
def img_size(b: bytes):
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", b[6:10])
    if b[:2] == b"BM":
        w, h = struct.unpack("<ii", b[18:26])
        return w, abs(h)
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            seg = struct.unpack(">H", b[i + 2:i + 4])[0]
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + seg
    return None


# 가천대 GPU 서버(R26BK01731854)의 규격표 그림은 1059×694였다. 로고·직인·서명은 이보다 훨씬 작다.
def big_picture(w, h):
    return w is not None and h is not None and w >= 600 and h >= 300


def my_frame(cols, chars, total, width=None):
    """표로 치지 않는 표. 칸 하나짜리 틀 표(쪽 테두리)와, 문서 전체를 담은 조달청 서식의 배치용 격자(21~36칸, 192~326행)다.
    c3(common.frame_table)는 '문서 글자의 절반 넘게 담은 표'도 틀로 치는데, 그러면 상세규격서의 규격표(4~8칸)까지 본문이 되어
    행 단위로 펼 수 없다. 2026-12-12 공고 30건과 수용 짝 문서에서 c3가 틀로 친 2칸 이상 표 49개 가운데 격자 폭 15칸 이상은 11개
    (조달청 공고서 서식 격자 10개, 입찰참가신청서 1개)였고, 나머지 38개는 상세규격서·사양서의 규격표와 작은 서식이었다."""
    return cols < 2 or (frame_table(cols, chars, total) and (width or cols) >= 15)


# ---- HWPX ----
def _hwpx(path: Path):
    z = zipfile.ZipFile(str(path))
    names = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n))
    roots = [ET.fromstring(z.read(n)) for n in names]
    total = sum(len("".join(r.itertext())) for r in roots) or 1
    bins = {}
    for n in z.namelist():
        if n.startswith("BinData/"):
            bins.setdefault(Path(n).stem, n)
    paras, tables, pics = [], [], []

    def sublists(el):
        for c in el:
            t = local(c.tag)
            if t == "subList":
                yield c
            elif t not in ("tbl", "header", "footer"):
                yield from sublists(c)

    def find_pics(el):
        if local(el.tag) == "pic":
            yield el
            return
        for c in el:
            if local(c.tag) not in ("subList", "tbl", "header", "footer"):
                yield from find_pics(c)

    def add_pic(pic, ctx):
        ref = next((e.get("binaryItemIDRef") for e in pic.iter() if local(e.tag) == "img"), None)
        name = bins.get(ref)
        data = z.read(name) if name else b""
        wh = img_size(data) if data else None
        pics.append({"anchor": len(paras) - 1 if paras else None, "page": None, "name": name or ref,
                     "w": wh[0] if wh else None, "h": wh[1] if wh else None, "size": len(data), "ctx": ctx})

    def walk_p(p, in_table, mine, ctx):
        """in_table은 c3의 표시(common._hwpx_items3와 같게), mine은 이 파서의 표시(my_frame)."""
        text, nested, boxes, found = "", [], [], []
        for run in p:
            if local(run.tag) != "run":
                continue
            for c in run:
                t = local(c.tag)
                if t == "t":
                    text += "".join(c.itertext())
                elif t == "tbl":
                    nested.append(c)
                else:
                    found.extend(find_pics(c))
                    boxes.extend(sublists(c))
        if text.strip():
            paras.append({"text": nfc(text.rstrip()), "in_table": in_table, "mine": mine, "ctx": ctx})
            if ctx is not None:
                cell = tables[ctx[0]]["cells"][ctx[1]]
                cell["lines"].append(paras[-1]["text"])
                cell["items"].append(len(paras) - 1)
        for pic in found:
            add_pic(pic, ctx)
        for sl in boxes:
            for q in sl:
                if local(q.tag) == "p":
                    walk_p(q, in_table, mine, ctx)
        for tbl in nested:
            cols, chars = int(tbl.get("colCnt", "1")), len("".join(tbl.itertext()))
            data = in_table or not frame_table(cols, chars, total)
            mdata = mine or not my_frame(cols, chars, total)
            tid = len(tables)
            tables.append({"t": tid, "fmt": "hwpx", "frame": not mdata, "c3frame": not data, "parent": ctx, "page": None,
                           "bbox": None, "sheet": None, "cells": []})
            for tr in tbl:
                if local(tr.tag) != "tr":
                    continue
                for tc in tr:
                    if local(tc.tag) != "tc":
                        continue
                    a = next((e for e in tc if local(e.tag) == "cellAddr"), None)
                    s = next((e for e in tc if local(e.tag) == "cellSpan"), None)
                    cell = {"r": int(a.get("rowAddr", 0)) if a is not None else 0,
                            "c": int(a.get("colAddr", 0)) if a is not None else 0,
                            "rs": max(1, int(s.get("rowSpan", 1))) if s is not None else 1,
                            "cs": max(1, int(s.get("colSpan", 1))) if s is not None else 1,
                            "lines": [], "items": []}
                    tables[tid]["cells"].append(cell)
                    cidx = len(tables[tid]["cells"]) - 1
                    for sub in tc:
                        if local(sub.tag) == "subList":
                            for q in sub:
                                if local(q.tag) == "p":
                                    walk_p(q, data, mdata, (tid, cidx))

    for root in roots:
        for p in root:
            if local(p.tag) == "p":
                walk_p(p, False, False, None)
    return {"fmt": "hwpx", "tables": tables, "pics": pics, "paras": paras}


# ---- HWP (unhwp) ----
def _hwp(path: Path):
    import unhwp
    res = unhwp.parse(str(path))
    j = json.loads(res.json)
    blobs = {}
    for im in res.iter_images():
        blobs[im.name] = im.data
    total = len(json.dumps(j["sections"], ensure_ascii=False)) or 1
    paras, tables, pics = [], [], []

    def add_pic(v, ctx):
        data = blobs.get(v.get("id"), b"")
        wh = img_size(data) if data else None
        pics.append({"anchor": len(paras) - 1 if paras else None, "page": None, "name": v.get("id"),
                     "w": wh[0] if wh else v.get("width"), "h": wh[1] if wh else v.get("height"),
                     "size": len(data), "ctx": ctx})

    def para(p, in_table, mine, ctx):
        content = p.get("content", [])
        runs = [r["Text"] for r in content if isinstance(r, dict) and "Text" in r]
        text = "".join(r.get("text", "") for r in runs)
        if text.strip():
            paras.append({"text": nfc(text.rstrip()), "in_table": in_table, "mine": mine, "ctx": ctx})
            if ctx is not None:
                cell = tables[ctx[0]]["cells"][ctx[1]]
                cell["lines"].append(paras[-1]["text"])
                cell["items"].append(len(paras) - 1)
        for r in content:
            if isinstance(r, dict) and "Image" in r:
                add_pic(r["Image"], ctx)

    def walk(content, in_table, mine, ctx):
        for c in content:
            (k, v), = c.items()
            if k == "Paragraph":
                para(v, in_table, mine, ctx)
            elif k == "Image":
                add_pic(v, ctx)
            elif k == "Table":
                rows = v.get("rows", [])
                cols = max((len(r.get("cells", [])) for r in rows), default=1)
                chars = len(json.dumps(v, ensure_ascii=False))
                data = in_table or not frame_table(cols, chars, total)
                # unhwp의 cols는 한 행의 칸 수라 병합이 많은 서식 격자에서 작게 나온다. 격자 폭은 colspan을 더해 센다.
                width = max((sum(max(1, x.get("colspan") or 1) for x in r.get("cells", [])) for r in rows), default=1)
                mdata = mine or not my_frame(cols, chars, total, width)
                tid = len(tables)
                tables.append({"t": tid, "fmt": "hwp", "frame": not mdata, "c3frame": not data, "parent": ctx, "page": None,
                               "bbox": None, "sheet": None, "cells": []})
                occ = set()
                for ri, row in enumerate(rows):
                    ci = 0
                    for cell in row.get("cells", []):
                        while (ri, ci) in occ:
                            ci += 1
                        rs, cs = max(1, cell.get("rowspan") or 1), max(1, cell.get("colspan") or 1)
                        occ.update((a, b) for a in range(ri, ri + rs) for b in range(ci, ci + cs))
                        tables[tid]["cells"].append({"r": ri, "c": ci, "rs": rs, "cs": cs, "lines": [], "items": []})
                        cidx = len(tables[tid]["cells"]) - 1
                        ci += cs
                        for p in cell.get("content", []):
                            if isinstance(p, dict) and "content" in p and "style" in p:
                                para(p, data, mdata, (tid, cidx))
                            elif isinstance(p, dict):
                                walk([p], data, mdata, (tid, cidx))
                        walk([{"Table": t} for t in cell.get("nested_tables", [])], data, mdata, (tid, cidx))

    for sec in j["sections"]:
        walk(sec["content"], False, False, None)
    return {"fmt": "hwp", "tables": tables, "pics": pics, "paras": paras}


# ---- PDF ----
def _put_back_marks(text, layer):
    """find_tables는 줄 상자가 셀 경계에 걸친 따옴표 같은 문장 부호를 버릴 때가 있다(‘컴퓨터서버 → 컴퓨터서버).
    글자층(layer)과 비교해 빠진 것이 문장 부호뿐이면 그 자리에 되돌리고, 다른 차이가 하나라도 있으면 손대지 않는다.
    띄어쓰기는 find_tables 쪽이 더 사람이 읽는 꼴이라 그대로 둔다."""
    pos = [i for i, ch in enumerate(text) if not ch.isspace()]
    a = "".join(text[i] for i in pos)
    b = re.sub(r"\s+", "", layer)
    if a == b or not a or len(b) - len(a) > 5:
        return text
    adds = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        if op != "insert" or not all(unicodedata.category(ch)[0] in "PS" for ch in b[j1:j2]):
            return text
        adds.append((i1, b[j1:j2]))
    out = text
    for i1, ins in sorted(adds, reverse=True):
        at = pos[i1] if i1 < len(pos) else pos[-1] + 1
        out = out[:at] + ins + out[at:]
    return out


def _layer_lines(page):
    out = []
    for blk in page.get_text("dict")["blocks"]:
        for ln in blk.get("lines", []):
            t = "".join(sp["text"] for sp in ln["spans"])
            if t.strip():
                x0, y0, x1, y1 = ln["bbox"]
                out.append((x0, x1, (y0 + y1) / 2, nfc(t)))
    return out


PUT_BACK = []  # 품질 보고에 되돌린 셀 수와 예를 적으려고 모은다


def _pdf(path: Path):
    import pymupdf
    doc = pymupdf.open(str(path))
    total = max(sum(len(p.get_text()) for p in doc), 1)
    tables, pics = [], []
    for pno, page in enumerate(doc, 1):
        layer = None
        for tb in page.find_tables().tables:
            chars = len(page.get_textbox(tb.bbox))
            c3frame = frame_table(tb.col_count, chars, total)
            frame = my_frame(tb.col_count, chars, total)
            data = tb.extract()
            rows = tb.rows
            nr, nc = len(rows), tb.col_count
            col_x = []
            for j in range(nc):
                xs = [row.cells[j][0] for row in rows if j < len(row.cells) and row.cells[j]]
                col_x.append(min(xs) if xs else None)
            row_y = [row.bbox[1] for row in rows]
            cells = []
            for i, row in enumerate(rows):
                for j, bb in enumerate(row.cells):
                    if bb is None:
                        continue
                    cs = 1
                    while j + cs < nc and j + cs < len(row.cells) and row.cells[j + cs] is None \
                            and (col_x[j + cs] is None or col_x[j + cs] < bb[2] - 1):
                        cs += 1
                    rs = 1
                    while i + rs < nr and j < len(rows[i + rs].cells) and rows[i + rs].cells[j] is None \
                            and row_y[i + rs] < bb[3] - 1:
                        rs += 1
                    text = nfc(data[i][j] or "") if i < len(data) and j < len(data[i]) else ""
                    if text.strip():
                        if layer is None:
                            layer = _layer_lines(page)
                        # 가로로 셀 밖까지 뻗은 줄은 옆 셀(글머리 기호만 든 좁은 칸 등)이 이미 가진 부호를 품고 있어 겹쳐 넣게 된다
                        inside = "\n".join(t for x0, x1, y, t in layer
                                            if bb[0] - 1 <= x0 and x1 <= bb[2] + 1 and bb[1] <= y <= bb[3])
                        fixed = _put_back_marks(text, inside)
                        if fixed != text:
                            PUT_BACK.append({"file": path.name, "page": pno, "before": text[:80], "after": fixed[:80]})
                            text = fixed
                    cells.append({"r": i, "c": j, "rs": rs, "cs": cs, "bbox": bb,
                                  "lines": [l.rstrip() for l in text.split("\n") if l.strip()], "items": []})
            tables.append({"t": len(tables), "fmt": "pdf", "frame": frame, "c3frame": c3frame, "parent": None, "page": pno,
                           "bbox": tuple(tb.bbox), "sheet": None, "cells": cells})
        # 글이 거의 없고 큰 그림이 쪽을 덮는 쪽: 규격표를 그림으로 붙였거나 스캔한 쪽이다
        chars = len(re.sub(r"\s+", "", page.get_text()))
        area = page.rect.width * page.rect.height
        cover = sum(max(0, (min(b[2], page.rect.width) - max(b[0], 0))) * max(0, (min(b[3], page.rect.height) - max(b[1], 0)))
                    for b in (im["bbox"] for im in page.get_image_info()))
        if chars < 50 and cover / area >= 0.3:
            pics.append({"anchor": None, "page": pno, "name": f"{pno}쪽", "w": None, "h": None, "size": None,
                         "ctx": None, "chars": chars, "cover": round(cover / area, 2)})
    return {"fmt": "pdf", "tables": tables, "pics": pics, "paras": None, "pages": len(doc)}


# ---- XLSX·XLS ----
def _cell_str(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if hasattr(v, "isoformat"):
        return v.isoformat(sep=" ") if hasattr(v, "hour") and (v.hour or v.minute) else v.date().isoformat() if hasattr(v, "date") else v.isoformat()
    return nfc(str(v))


def _sheet_table(t, fmt, sheet, values, merges):
    """values: {(r, c): str}, merges: [(r0, c0, r1, c1)] 끝 포함."""
    covered, span = set(), {}
    for r0, c0, r1, c1 in merges:
        span[(r0, c0)] = (r1 - r0 + 1, c1 - c0 + 1)
        covered.update((a, b) for a in range(r0, r1 + 1) for b in range(c0, c1 + 1) if (a, b) != (r0, c0))
    cells = []
    for (r, c), v in sorted(values.items()):
        if (r, c) in covered or not v.strip():
            continue
        rs, cs = span.get((r, c), (1, 1))
        cells.append({"r": r, "c": c, "rs": rs, "cs": cs, "lines": [l.rstrip() for l in v.split("\n") if l.strip()], "items": []})
    # 빈 행·열은 행 펴기와 마크다운 표를 늘리기만 하므로 번호를 당긴다
    rows = sorted({x for cell in cells for x in range(cell["r"], cell["r"] + cell["rs"])})
    cols = sorted({x for cell in cells for x in range(cell["c"], cell["c"] + cell["cs"])})
    rmap, cmap = {r: i for i, r in enumerate(rows)}, {c: i for i, c in enumerate(cols)}
    for cell in cells:
        r1, c1 = cell["r"] + cell["rs"] - 1, cell["c"] + cell["cs"] - 1
        cell["r"], cell["c"] = rmap[cell["r"]], cmap[cell["c"]]
        cell["rs"], cell["cs"] = rmap[r1] - cell["r"] + 1, cmap[c1] - cell["c"] + 1
    return {"t": t, "fmt": fmt, "frame": False, "c3frame": None, "parent": None, "page": None, "bbox": None, "sheet": sheet, "cells": cells}


def _xlsx(path: Path):
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True)
    tables = []
    for ws in wb.worksheets:
        values = {(c.row - 1, c.column - 1): _cell_str(c.value) for row in ws.iter_rows() for c in row if c.value is not None}
        merges = [(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1) for m in ws.merged_cells.ranges]
        tab = _sheet_table(len(tables), "xlsx", nfc(ws.title), values, merges)
        if tab["cells"]:
            tables.append(tab)
    return {"fmt": "xlsx", "tables": tables, "pics": [], "paras": None}


def _xls(path: Path):
    import xlrd
    try:
        book = xlrd.open_workbook(str(path), formatting_info=True)
    except NotImplementedError:
        book = xlrd.open_workbook(str(path))
    tables = []
    for sh in book.sheets():
        values = {}
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    v = _cell_str(xlrd.xldate_as_datetime(cell.value, book.datemode))
                else:
                    v = _cell_str(cell.value)
                if v:
                    values[(r, c)] = v
        merges = [(r0, c0, r1 - 1, c1 - 1) for r0, r1, c0, c1 in getattr(sh, "merged_cells", [])]
        tab = _sheet_table(len(tables), "xls", nfc(sh.name), values, merges)
        if tab["cells"]:
            tables.append(tab)
    return {"fmt": "xls", "tables": tables, "pics": [], "paras": None}


def parse(path):
    path = Path(path)
    fmt = sniff(path)
    fn = {"hwpx": _hwpx, "hwp": _hwp, "pdf": _pdf, "xlsx": _xlsx, "xls": _xls}.get(fmt)
    if fn is None:
        raise ValueError(f"읽지 못하는 형식: {fmt}")
    return fn(path)


# ---- 행 단위로 펴기 (모든 형식 공통) ----
SQUASH = re.compile(r"[\s 　•·∙◦▪▫○●◎◇◆□■▣▶▷►▸\-–—※*★☆✓✔❍❏❑-]+")


def squash(s):
    """원문 대조용: 공백과 글머리표를 지운다(도구마다 띄어쓰기가 다르고, HWP 글머리표는 사용자 정의 글자로 나온다)."""
    return SQUASH.sub("", nfc(s))


def cell_text(cell, sep="\n"):
    return sep.join(cell["lines"])


def grid_of(cells):
    nr = max((c["r"] + c["rs"] for c in cells), default=0)
    nc = max((c["c"] + c["cs"] for c in cells), default=0)
    grid = [[None] * nc for _ in range(nr)]
    for k, c in enumerate(cells):
        for a in range(c["r"], c["r"] + c["rs"]):
            for b in range(c["c"], c["c"] + c["cs"]):
                if grid[a][b] is None:
                    grid[a][b] = k
    return grid


# 머리 칸 낱말. 칸 이름은 확실할 때만 붙이므로, 머리 행의 모든 칸이 이 낱말을 담아야 머리 행으로 본다.
HEAD_WORD = re.compile(
    r"구분|항목|내용|규격|사양|품명|품목|물품|수량|단위|비고|세부|요구|명세|번호|순번|연번|성능|기능|기준|용도|모델|제조|제작|"
    r"단가|금액|가격|합계|구성|부품|장비|기술|사항|조건|설명|분류|종류|명칭|유형|방식|용량|수준|대상|기간|일자|장소|위치|"
    r"평가|배점|점수|등급|업체|최소|권장|필수|요건|상세|규모|옵션|정의|제품|분야|부문|문의|납품|기한|차수|목적|방법|담당|"
    r"명$|^No\.?$|^NO\.?$",
    re.I)
VALUE_LIKE = re.compile(r"\d|이상|이하|있을\s*것|할\s*것|[다함음]\.?$")


def _labelish(text):
    t = re.sub(r"\s+", "", text)
    return 0 < len(t) <= 15 and "\n" not in text.strip() and not VALUE_LIKE.search(t) and HEAD_WORD.search(t) is not None


def _names(cells, grid, rows):
    names = {}
    for col in range(len(grid[0])):
        parts = []
        for r in rows:
            k = grid[r][col]
            t = re.sub(r"\s+", " ", cell_text(cells[k])).strip() if k is not None else ""
            if t and t not in parts:
                parts.append(t)
        if parts:
            names[col] = " ".join(parts)
    return names


def header_of(cells, grid):
    """머리 행 판정(조사 문서 위험 4). 맨 앞 '표 전체 폭 한 칸' 행은 제목으로 건너뛴다.
    머리 줄은 한 줄 또는 두 줄(첫 줄 칸의 행 병합 크기)이고, 그 모든 칸이 짧은 머리 낱말이며, 아래에 자료 행이 있을 때만 인정한다.
    키-값 표('모 델 명 | PC(…) | 수 량 | 12대')는 값 칸이 머리 낱말이 아니거나 숫자를 담아 걸러진다.
    돌려주는 것: (머리가 시작하는 행, 머리 행 수, {열: 칸 이름}) 또는 None."""
    nr = len(grid)
    nc = len(grid[0]) if nr else 0
    h0 = 0
    while h0 < nr and len({k for k in grid[h0] if k is not None}) == 1 and nc > 1:
        h0 += 1
    if h0 >= nr or nc < 2:
        return None
    starts = [k for k in dict.fromkeys(grid[h0]) if k is not None and cells[k]["r"] == h0]
    if len(starts) < 2:
        return None
    k_rows = max(cells[k]["rs"] for k in starts)
    if k_rows > 2 or nr - (h0 + k_rows) < 1:
        return None
    block = {k for r in range(h0, h0 + k_rows) for k in grid[r] if k is not None}
    if any(cells[k]["r"] < h0 for k in block):
        return None
    texts = [cell_text(cells[k]) for k in block]
    if not all(_labelish(t) for t in texts if t.strip()) or sum(1 for t in texts if not t.strip()) > 1:
        return None
    # 한 줄 머리에 세 열 넘게 걸친 칸이 있으면 그 아래 행이 진짜 머리다('업체명 | 업체이름 기재' 기재란, 2026-12-12 표본 HWP-08)
    if k_rows == 1 and any(cells[k]["cs"] >= 3 for k in starts):
        return None
    # 키-값 표(요구사항 정의표 '요구사항 분류 | 기능 요구사항 / 요구사항 고유번호 | SFR-03 …')는 첫 열 자료 칸도 머리 낱말이다(표본 HWPX-05·07·10, HWP-07)
    firsts = [cell_text(cells[grid[r][0]]) for r in range(h0 + k_rows, nr)
              if grid[r][0] is not None and cells[grid[r][0]]["r"] == r and cells[grid[r][0]]["lines"]]
    if firsts and sum(_labelish(t) for t in firsts) * 2 >= len(firsts):
        return None
    names = _names(cells, grid, range(h0, h0 + k_rows))
    return (h0, k_rows, names) if names else None


INHERIT_MAX = 60  # 행 병합 칸을 아래 행이 이어 받을 때, 긴 글(규격 묶음)은 되풀이하지 않는다


def rows_of(table):
    """표 하나를 행 목록으로 편다. 머리 행은 칸 이름으로만 쓰고 단위로 내지 않는다.
    표 전체 폭 한 칸 행(제목·주석)과, 이름이 다른 여러 열에 걸친 칸에는 이름을 붙이지 않는다."""
    cells = table["cells"]
    if not cells:
        return [], None
    grid = grid_of(cells)
    head = header_of(cells, grid)
    names = dict(head[2]) if head else {}
    skip = set(range(head[0], head[0] + head[1])) if head else set()
    nc = len(grid[0])
    out = []
    for r, line in enumerate(grid):
        if r in skip:
            continue
        ks = [k for k in dict.fromkeys(line) if k is not None]
        title = len(ks) == 1 and nc > 1 and cells[ks[0]]["cs"] == nc
        filled = [k for k in ks if cells[k]["lines"]]
        # 한 시트에 표가 여럿인 엑셀(국과연 물품명세서)처럼 표 가운데 새 머리 행이 오면 그 아래부터 그 이름을 쓴다
        if head and not title and r > max(skip) and len(filled) >= 2 and all(cells[k]["r"] == r for k in filled) \
                and all(_labelish(cell_text(cells[k])) for k in filled) and r + 1 < len(grid):
            names = _names(cells, grid, [r])
            continue
        row = {"t": table["t"], "r": r, "title": title, "cells": []}
        for k in ks:
            cell = cells[k]
            if not cell["lines"]:
                continue
            inherited = cell["r"] < r
            if inherited and len(cell_text(cell, "")) > INHERIT_MAX:
                continue
            nm = {names.get(c) for c in range(cell["c"], cell["c"] + cell["cs"])}
            name = nm.pop() if len(nm) == 1 and not title else None
            row["cells"].append({"k": k, "c": cell["c"], "name": name, "lines": cell["lines"], "inherited": inherited})
        if row["cells"] and not all(c["inherited"] for c in row["cells"]):
            out.append(row)
    return out, head


def render_cell(c, named):
    v = "\n".join(c["lines"])
    return f"{c['name']}: {v}" if named and c["name"] else v


def render_row(row, named=True):
    return " | ".join(render_cell(c, named) for c in row["cells"])


# 칸 안 줄 앞 기호(•, -, ①, ○, ▶, 1) 등). c3의 기호 판정을 그대로 쓰되 숫자만 있는 줄(값)은 기호로 보지 않는다.
PUA = re.compile(r"^\s*[-]")


def line_marker(text):
    if PUA.match(text):
        return "PUA"
    m = common.marker_of3(text)
    return None if m in (None, "쪽번호꼴") else m


def split_cell(lines):
    """칸 안 여러 줄을 기호 줄마다 조각으로 나눈다. 기호 줄이 둘 이상일 때만 나눈다.
    조각 = {lines: [원문 줄], parents: [상위 조각의 첫 줄]}. 기호 종류가 스택에 있으면 형제, 없으면 하위로 본다(c3 ③과 같은 생각)."""
    marks = [line_marker(l) for l in lines]
    if sum(m is not None for m in marks) < 2:
        return None
    pieces, stack = [], []
    for line, m in zip(lines, marks):
        if m is None and pieces:
            pieces[-1]["lines"].append(line)
            continue
        if m is not None:
            while stack and m in [s[0] for s in stack]:
                if stack.pop()[0] == m:
                    break
        parents = [s[1] for s in stack if len(s[1]) <= 60]
        pieces.append({"lines": [line], "parents": parents})
        if m is not None:
            stack.append((m, line.strip()))
    return pieces
