"""문서의 줄과 제목 짜임(c3). 파일에서 문단·줄과 글자 정보를 뽑고(common v3), 줄 앞 기호로 항목 단계를 정하고(run3 c3),
문장으로 나눠 제목 나무를 만든다(tree3). 2026-12-10 시험 4 뒤 고정한 코드를 그대로 옮겼다."""
import json
import math
import re
import unicodedata
from pathlib import Path

import pymupdf
import unhwp


# 출처: research/2026-12-10-structure/common.py
ROMAN = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
HANGUL_SEQ = "가나다라마바사아자차카타파하"
# 줄 맨 앞 기호. 긴 꼴을 먼저 둔다(예: "1.1."이 "1."보다 먼저).
MARKER = re.compile(
    r"^\s*("
    r"제\s*\d+\s*[장절조항관편]"
    r"|[" + ROMAN + r"]+\s*[.)]?"
    r"|\d+\s*-\s*\d+\s*[.)]"
    r"|\d+\s*\.\s*\d+\s*\.\s*\d+\.?"
    r"|\d+\s*\.\s*\d+\.?(?!\d)"
    r"|\(\s*\d+\s*\)|\d+\s*\)|\d+\s*\.(?!\d)"
    r"|\(\s*[" + HANGUL_SEQ + r"]\s*\)|[" + HANGUL_SEQ + r"]\s*\)|[" + HANGUL_SEQ + r"]\s*\.(?=[\s「『(\[<“‘'\"])"
    r"|[" + CIRCLED + r"]|[㉮-㉻㈀-㈍]"
    r"|[A-Za-z]\s*[.)](?=\s)|\(\s*[A-Za-z]\s*\)"
    r"|<[^>]{1,20}>|\[[^\]]{1,20}\]|【[^】]{1,20}】|《[^》]{1,20}》"
    r"|[□■◇◆○●◎◦▪▫▣▶▷►•·∙\-–※*★☆➀✓✔❍❏❑]"
    r")"
)
PAGE_NO = re.compile(r"^\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*$|^\s*\d{1,3}\s*/\s*\d{1,3}\s*$|^\s*-\s*\d+\s*-\s*$")


# 출처: research/2026-12-10-structure/common.py
def norm_marker(m: str) -> str:
    """기호를 형식 이름으로 바꾼다. 예: '3.' -> 'N.', '다)' -> '가)', '(2)' -> '(N)'."""
    s = re.sub(r"\s+", "", m)
    if re.fullmatch(r"제\d+[장절조항관편]", s):
        return "제N" + s[-1]
    s = re.sub(r"^[A-Za-z](?=[.)]$)", "A", s)
    s = re.sub(r"^\([A-Za-z]\)$", "(A)", s)
    s = re.sub(r"\d+", "N", s)
    s = re.sub("[" + HANGUL_SEQ + "]", "가", s)
    s = re.sub("[" + ROMAN + "]+", "Ⅰ", s)
    s = re.sub("[" + CIRCLED + "]", "①", s)
    s = re.sub("[㉮-㉻]", "㉮", s)
    s = re.sub("[㈀-㈍]", "㈀", s)
    if re.fullmatch(r"<[^>]+>", s): return "<글>"
    if re.fullmatch(r"\[[^\]]+\]", s): return "[글]"
    if re.fullmatch(r"【[^】]+】", s): return "【글】"
    if re.fullmatch(r"《[^》]+》", s): return "《글》"
    return s


# 출처: research/2026-12-10-structure/common.py
def marker_of(text: str):
    if PAGE_NO.match(text):
        return "쪽번호꼴"
    m = MARKER.match(text)
    return norm_marker(m.group(1)) if m else None


# 출처: research/2026-12-10-structure/common.py
# ---- v3 (2026-12-10 성일 결정 bj-261210-30: 찾은 것을 적용해 다시 실험) ----
LAW_ARTICLE_REF = re.compile(r"^\s*제\s*\d+\s*[조항호]\s*(의\s*\d+\s*)?[에의및제를와과로]")
TITLE_SKIP = re.compile(r"^[\s\-–—=_·.]+$")
APPX_BARE = re.compile(r"[\[［【<〈(〔]?\s*(별지|별첨|서식|양식)\s*(제\s*)?\d+\s*호?\s*[\]］】>〉)〕]?")


# 출처: research/2026-12-10-structure/common.py
def marker_of3(text: str):
    if LAW_ARTICLE_REF.match(text) or TITLE_SKIP.match(text):
        return None
    return marker_of(text)


# 출처: research/2026-12-10-structure/common.py
def _visual_lines(block):
    """성일 결정 bj-261210-75(시험 4): 연세의료원 PDF(R26BK01788858)는 한 줄이 조각마다 다른 줄로 나오고 순서도 뒤섞인다
    ('입찰개요' 다음에 '1.', '가' … '.'). 같은 블록에서 높이가 같은 조각은 왼쪽부터 이어 한 줄로 만든다."""
    lines = [ln for ln in block.get("lines", []) if any(s["text"].strip() for s in ln["spans"])]
    rows = []
    for ln in lines:
        size = max(s["size"] for s in ln["spans"])
        row = next((r for r in rows if abs(r["y"] - ln["bbox"][1]) < 0.4 * size), None)
        if row is None:
            rows.append({"y": ln["bbox"][1], "lines": [ln]})
        else:
            row["lines"].append(ln)
    out = []
    for r in rows:
        parts = sorted(r["lines"], key=lambda ln: ln["bbox"][0])
        if parts == r["lines"]:
            # 순서가 맞는 조각은 예전처럼 따로 둔다: 뒤 조각은 아래 문단 잇기에서 앞 줄에 붙는다(다른 PDF의 줄 번호를 바꾸지 않는다)
            out += [{"spans": ln["spans"], "bbox": ln["bbox"], "text": "".join(s["text"] for s in ln["spans"])} for ln in parts]
            continue
        spans = [s for ln in parts for s in ln["spans"]]
        bbox = (min(ln["bbox"][0] for ln in parts), min(ln["bbox"][1] for ln in parts),
                max(ln["bbox"][2] for ln in parts), max(ln["bbox"][3] for ln in parts))
        text, x1 = "", None
        for ln in parts:
            t = "".join(s["text"] for s in ln["spans"])
            gap = x1 is not None and ln["bbox"][0] - x1 > 0.3 * max(s["size"] for s in ln["spans"])
            text += (" " if gap and text and not text.endswith(" ") and not t.startswith(" ") else "") + t
            x1 = ln["bbox"][2]
        out.append({"spans": spans, "bbox": bbox, "text": text})
    return out


# 출처: research/2026-12-10-structure/common.py
def _pdf_tables(doc, total):
    """성일 결정 bj-261210-75: PDF는 표를 알려 주지 않아 표 안의 '-' 목록이 항목으로 읽혔다(한국외대 R26BK01765125). 칸이 둘 이상이고 쪽 틀이 아닌 표만 센다."""
    boxes = {}
    for pno, page in enumerate(doc, 1):
        for t in page.find_tables().tables:
            if not frame_table(t.col_count, len(page.get_textbox(t.bbox)), total):
                boxes.setdefault(pno, []).append(t.bbox)
    return boxes


# 출처: research/2026-12-10-structure/common.py
def _pdf_items3(path: Path):
    """줄을 문단으로 잇는다: 같은 블록 안에서 기호로 시작하지 않는 줄은 앞 문단에 붙인다. src는 줄 순번(v2 items의 i)."""
    items, n = [], 0
    doc = pymupdf.open(str(path))
    tables = _pdf_tables(doc, max(sum(len(p.get_text()) for p in doc), 1))
    for pno, page in enumerate(doc, 1):
        h, w = page.rect.height, page.rect.width
        inside = lambda bb: any(x0 <= (bb[0] + bb[2]) / 2 <= x1 and y0 <= (bb[1] + bb[3]) / 2 <= y1 for x0, y0, x1, y1 in tables.get(pno, []))
        for b in page.get_text("dict")["blocks"]:
            cur = None
            for ln in _visual_lines(b):
                spans = [s for s in ln["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = unicodedata.normalize("NFC", ln["text"].rstrip())
                bold = bool(spans[0]["flags"] & 16) or "bold" in spans[0]["font"].lower()
                size = round(max(s["size"] for s in spans), 1)
                starts = marker_of3(text) is not None
                if cur is None or starts or inside(ln["bbox"]) != bool(cur["in_table"]):
                    cur = {"text": text, "size": size, "bold": bold, "in_table": inside(ln["bbox"]) or None, "page": pno,
                           "y": round(ln["bbox"][1] / h, 3), "x0": round(ln["bbox"][0] / w, 3),
                           "x1": round(ln["bbox"][2] / w, 3), "align": None, "src": [n],
                           # 한국외대 PDF(R26BK01765125)는 줄 앞 빈칸으로 들여 써서 줄 상자 왼쪽이 모두 같다: HWP처럼 빈칸을 더한다
                           "indent": round(ln["bbox"][0] + (len(text) - len(text.lstrip(" "))) * size * 0.5, 1)}
                    items.append(cur)
                else:
                    sep = "" if cur["text"].endswith(("-", "(")) else " "
                    cur["text"] += sep + text.strip()
                    cur["x1"] = max(cur["x1"], round(ln["bbox"][2] / w, 3))
                    cur["src"].append(n)
                n += 1
    return items


# 출처: research/2026-12-10-structure/common.py
def items_of3(path):
    path = Path(path)
    # 확장자를 믿지 않는다: 대구지방조달청 공고(R26BK01755212)는 HWP 5.x 파일에 .hwpx가 붙어 있었다(2026-12-10).
    head = path.read_bytes()[:8]
    ext = ".hwpx" if head[:2] == b"PK" else ".hwp" if head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" else ".pdf" if head[:4] == b"%PDF" else path.suffix.lower()
    items = _hwpx_items3(path) if ext == ".hwpx" else _hwp_items3(path) if ext == ".hwp" else _pdf_items3(path)
    sizes = sorted(it["size"] for it in items if it.get("size"))
    body = sizes[len(sizes) // 2] if sizes else None
    for i, it in enumerate(items):
        it["i"] = i
        it["text"] = unicodedata.normalize("NFC", it["text"])
        it["marker"] = marker_of3(it["text"])
        t = it["text"].strip()
        # 성일 결정 bj-261210-75: 기호 없는 별첨 머리 줄('별지1', '(서식1)')도 후보로 세운다(청강문화산업대·유한대, 시험 3)
        if it["marker"] is None and APPX_BARE.fullmatch(t):
            it["marker"] = "별첨"
        if it["marker"] is None and not it.get("in_table") and 2 <= len(t) <= 30 and not TITLE_SKIP.match(t) \
                and len(re.findall(r"[가-힣]", t)) >= 2 and not t.endswith(("다.", "다", "음.", "함.")):
            centered = it.get("align") == "Center" or (it.get("x0") is not None and abs((it["x0"] + it["x1"]) / 2 - 0.5) < 0.06 and it["x1"] - it["x0"] < 0.6)
            big = body is not None and it.get("size") and it["size"] >= body + 2
            if it.get("bold") or big or centered:
                it["marker"] = "제목줄"
        it["body_size"] = body
    return items


# 출처: research/2026-12-10-structure/common.py
# HWPX: unhwp가 글자 크기를 비워 두므로 XML을 직접 읽는다. 칸이 하나뿐인 세로 표는 쪽 틀로 쓴 것이라 '표 안'으로 치지 않는다.
def _local(tag):
    return tag.rsplit("}", 1)[-1]


# 출처: research/2026-12-10-structure/common.py
def frame_table(cols, chars, total):
    """쪽 틀로 쓴 표: 칸이 하나뿐인 세로 표(KAIST)나 문서 글자의 절반 넘게 담은 표(조달청 서식 201행 30칸, G1)."""
    return cols < 2 or chars / total >= 0.5


# 출처: research/2026-12-10-structure/common.py
def _hwpx_items3(path: Path):
    import zipfile
    import xml.etree.ElementTree as ET
    z = zipfile.ZipFile(str(path))
    head = ET.fromstring(z.read("Contents/header.xml"))
    chars = {}
    for cp in head.iter():
        if _local(cp.tag) == "charPr":
            chars[cp.get("id")] = (int(cp.get("height", "1000")) / 100,
                                   any(_local(c.tag) == "bold" for c in cp))
    paras = {}
    for pp in head.iter():
        if _local(pp.tag) == "paraPr":
            al = next((c.get("horizontal") for c in pp if _local(c.tag) == "align"), None)
            # ※ 규칙(bj-261210-57)이 "더 들여 쓴 목록"을 보므로 첫 줄이 시작하는 자리(pt)를 남긴다. HWPUNIT 100 = 1pt.
            left = next((int(c.get("value", 0)) for c in pp.iter() if _local(c.tag) == "left"), 0) / 100
            intent = next((int(c.get("value", 0)) for c in pp.iter() if _local(c.tag) == "intent"), 0) / 100
            paras[pp.get("id")] = (al, left + max(intent, 0))
    items = []
    names = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n))
    roots = [ET.fromstring(z.read(n)) for n in names]
    total = sum(len("".join(r.itertext())) for r in roots) or 1

    def sublists(el):
        """그림 상자(글상자) 속 문단 묶음. 표는 따로 걷고, 찾은 묶음 안으로는 들어가지 않는다(그 안은 walk_p가 걷는다)."""
        for c in el:
            t = _local(c.tag)
            if t == "subList":
                yield c
            elif t not in ("tbl", "header", "footer"):  # 쪽마다 되풀이되는 머리글·꼬리글은 본문이 아니다
                yield from sublists(c)

    def walk_p(p, in_table):
        text, first, nested, boxes = "", None, [], []
        for run in p:
            if _local(run.tag) != "run":
                continue
            for c in run:
                t = _local(c.tag)
                if t == "t":
                    s = "".join(c.itertext())
                    if s.strip() and first is None:
                        first = run.get("charPrIDRef")
                    text += s
                elif t == "tbl":
                    nested.append(c)
                else:
                    # 조달청 서식(N1)은 공고안내 1.~10.을 그림 상자에 넣어 글의 70%가 빠졌다(2026-12-10).
                    boxes.extend(sublists(c))
        if text.strip():
            size, bold = chars.get(first, (None, False))
            al, ind = paras.get(p.get("paraPrIDRef"), (None, 0))
            lead = len(text) - len(text.lstrip(" \u3000"))
            items.append({"text": text.rstrip(), "size": size, "bold": bold, "in_table": in_table,
                          "page": None, "y": None, "align": "Center" if al == "CENTER" else al,
                          "indent": round(ind + lead * (size or 10) * 0.5, 1)})
        for sl in boxes:
            for q in sl:
                if _local(q.tag) == "p":
                    walk_p(q, in_table)
        for tbl in nested:
            data = in_table or not frame_table(int(tbl.get("colCnt", "1")), len("".join(tbl.itertext())), total)
            for tr in tbl:
                if _local(tr.tag) != "tr":
                    continue
                for tc in tr:
                    if _local(tc.tag) != "tc":
                        continue
                    for sub in tc:
                        if _local(sub.tag) == "subList":
                            for q in sub:
                                if _local(q.tag) == "p":
                                    walk_p(q, data)

    for root in roots:
        for p in root:
            if _local(p.tag) == "p":
                walk_p(p, False)
    return items


# 출처: research/2026-12-10-structure/common.py
def _hwp_items3(path: Path):
    """HWP: unhwp JSON에서 뽑되, 칸이 하나뿐인 세로 표는 '표 안'으로 치지 않는다."""
    j = json.loads(unhwp.parse(str(path)).json)
    items = []

    def para(p, in_table):
        runs = [r["Text"] for r in p.get("content", []) if isinstance(r, dict) and "Text" in r]
        text = "".join(r.get("text", "") for r in runs)
        if not text.strip():
            return
        vis = [r for r in runs if r.get("text", "").strip()]
        sizes = [r["style"]["font_size"] for r in vis if r.get("style") and r["style"].get("font_size")]
        size = max(sizes) if sizes else None
        lead = len(text) - len(text.lstrip(" \u3000"))
        # HWP는 unhwp가 여백 값을 주지 않아 들여쓰기 단계(10pt로 셈)와 줄 앞 빈칸으로만 가늠한다.
        items.append({"text": text.rstrip(), "size": size,
                      "bold": bool(vis) and bool(vis[0].get("style", {}).get("bold")),
                      "in_table": in_table, "page": None, "y": None, "align": p.get("style", {}).get("alignment"),
                      "indent": round((p.get("style", {}).get("indent_level") or 0) * 10 + lead * (size or 10) * 0.5, 1)})

    def walk(content, in_table):
        for c in content:
            (k, v), = c.items()
            if k == "Paragraph":
                para(v, in_table)
            elif k == "Table":
                cols = max((len(r.get("cells", [])) for r in v.get("rows", [])), default=1)
                data = in_table or not frame_table(cols, len(json.dumps(v, ensure_ascii=False)), total)
                for row in v.get("rows", []):
                    for cell in row.get("cells", []):
                        for p in cell.get("content", []):
                            if isinstance(p, dict) and "content" in p and "style" in p:
                                para(p, data)
                            elif isinstance(p, dict):
                                walk([p], data)
                        # 칸 안의 표는 content가 아니라 nested_tables에 있다. 국보연(N3) 청렴 서약서 상자가 통째로 빠졌다(2026-12-10).
                        walk([{"Table": t} for t in cell.get("nested_tables", [])], data)

    total = len(json.dumps(j["sections"], ensure_ascii=False)) or 1
    for sec in j["sections"]:
        walk(sec["content"], False)
    return items


# 출처: research/2026-12-10-structure/run3.py
NOTES = {"※", "*", "★"}
LAW = {"N.": 0, "N-N.": 0, "제N조": 0, "가.": 1, "N)": 2, "가)": 3, "(N)": 4, "(가)": 5, "①": 6, "㉮": 7}
HIGHER = {"제N장": -2, "제N절": -1.5, "Ⅰ.": -1}
APPX4 = re.compile(r"^\s*[\[［【<〈(〔]\s*(별첨|붙임|첨부|서식|별지|양식)\s*(제?\s*\d+\s*호?)?\s*[\]］】>〉)〕]")
TOL = 4  # 법령 순서를 거스르는 들여쓰기(부산대 ② 5.5pt 아래 1. 11pt). PDF의 줄 위치 흔들림(3pt)보다 커야 한다


# 출처: research/2026-12-10-structure/run3.py
def note_title(it, nxt):
    """성일 결정 bj-261210-57: ※·* 줄 아래에 더 들여 쓴 목록이 딸리면 그 ※ 줄은 항목이다."""
    return (it["marker"] in NOTES and nxt is not None and nxt["marker"] not in NOTES | {"제목줄", "쪽번호꼴"}
            and not it.get("in_table") and not nxt.get("in_table") and nxt["i"] - it["i"] <= 2
            and it.get("indent") is not None and nxt.get("indent") is not None and nxt["indent"] - it["indent"] >= 2)


# 출처: research/2026-12-10-structure/run3.py
def fixed_label(it):
    """코드로 정하는 칸. None이면 묻는다."""
    m = it["marker"]
    if it.get("in_table") or m == "별첨":
        return "본문"
    if m == "쪽번호꼴":
        return "쪽번호" if it.get("page") and (it["y"] > 0.92 or it["y"] < 0.06) else "본문"
    if m == "N.N.N." and re.match(r"^\s*(19|20)\d\d\s*\.", it["text"]):
        return "본문"
    if m in NOTES:
        return "본문"
    return None


# 출처: research/2026-12-10-structure/run3.py
def signatures(cands):
    """기호마다 글자 크기를 1.5pt 넘게 벌어지는 곳에서 나눈다."""
    by = {}
    for it in cands:
        by.setdefault(it["marker"], []).append(it)
    sig = {}
    for m, lst in by.items():
        sizes = sorted({it["size"] for it in lst if it["size"] is not None})
        groups, cur = [], []
        for s in sizes:
            if cur and s - cur[-1] >= 1.5:
                groups.append(cur); cur = []
            cur.append(s)
        if cur: groups.append(cur)
        for it in lst:
            if it["size"] is None:
                sig[it["i"]] = f"{m}@?"
            else:
                g = next(g for g in groups if it["size"] in g)
                sig[it["i"]] = f"{m}@{g[len(g) // 2]:g}"
    return sig


# 출처: research/2026-12-10-structure/run3.py
# common의 ROMAN(기호 정규식용 글)과 한 모듈에 들어와 이름을 바꿨다
ROMAN_NUM = {c: i + 1 for i, c in enumerate("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ")}


# 출처: research/2026-12-10-structure/run3.py (ROMAN을 ROMAN_NUM으로)
def number_of(text):
    m = re.search(r"\d+", text)
    if m:
        return int(m.group())
    r = next((c for c in text if c in ROMAN_NUM), None)
    return ROMAN_NUM.get(r)


# 출처: research/2026-12-10-structure/run3.py
def body_start(cands, items_n, by_size=False):
    """머리말의 근거 규정 목록과 서약서도 '1.'로 시작한다. 글자 크기 차이는 모아찍기 PDF에서 사라지므로(H2 0.7pt),
    맨 위 번호가 1부터 다시 시작하는 묶음 가운데 가장 많은 줄을 거느린 묶음을 본문으로 본다."""
    ranked = [it for it in cands if fixed_label(it) is None and (it["marker"] in LAW or it["marker"] in HIGHER)]
    if not ranked:
        return None
    rank = lambda it: HIGHER.get(it["marker"], LAW.get(it["marker"]))
    top = min(rank(it) for it in ranked)
    tops = [x for x in ranked if rank(x) == top]
    if by_size and any(x["size"] for x in tops):
        big = max(x["size"] or 0 for x in tops)
        tops = [x for x in tops if x["size"] is not None and big - x["size"] < 1.5]
    runs, prev = [], None
    for it in tops:
        n = number_of(it["text"])
        if not runs or n is None or prev is None or n == 1 or n < prev:
            runs.append(it["i"])
        prev = n
    ends = runs[1:] + [items_n]
    return max(zip(runs, ends), key=lambda r: r[1] - r[0])[0]


# 출처: research/2026-12-10-structure/run3.py
# 서명·서식의 날짜 줄: '2026. 9.', '2026.   .   .', '20   .   .   .'(부산대·한국외대·TTA·가천대, 시험 3)
DATE_LINE = re.compile(r"^\s*(19|20)\d{0,2}\s*\.(\s*\d{0,2}\s*\.){0,2}\s*(\(.\))?\s*$|^\s*(19|20)\d\d\s*\.\s*\d{1,2}\s*\.")


# 출처: research/2026-12-10-structure/run3.py
def c0v4(items, notes=False):
    """c0과 같되 기호의 순위를 스택에서 정한다(c3 ③)."""
    cands = [it for it in items if it["marker"]]
    out, stack = {}, []  # stack: (순위, 줄, 묶음, 들여쓰기)
    maxsize = {}
    for it in cands:
        if it["size"] is not None and fixed_label(it) is None:
            maxsize[it["marker"]] = max(maxsize.get(it["marker"], 0), it["size"])
    sig = signatures([it for it in cands if fixed_label(it) is None and it["marker"] != "별첨"])

    def child_of_top():
        top = stack[-1][0] if stack else -0.5
        return (top + min([v for v in LAW.values() if v > top] + [math.floor(top) + 1])) / 2

    def deeper(ind):
        return ind is not None and stack and stack[-1][3] is not None and ind - stack[-1][3] >= TOL

    def sibling_or_child(s):
        # 들여쓰기는 보지 않는다: PDF는 같은 목록도 줄마다 3pt씩 흔들리고(천문연 F2), ※ 안내 아래 목록은 더 들여 쓰인다(KAIST H1)
        same = next((e for e in reversed(stack) if e[2] == s), None)
        return same[0] if same else child_of_top()

    pending = None
    for k, it in enumerate(cands):
        nxt = cands[k + 1] if k + 1 < len(cands) else None
        if notes and note_title(it, nxt):
            pending = it; continue
        fx = "본문" if it["marker"] == "별첨" or (it["marker"] in ("N.", "N.N.", "N.N.N.") and DATE_LINE.match(it["text"])) else fixed_label(it)
        if fx or it["marker"] == "제목줄":
            if pending is not None:
                out[pending["i"]] = "본문"; pending = None
            out[it["i"]] = fx or "본문"; continue
        m, s, ind = it["marker"], sig[it["i"]], it.get("indent")
        demoted = it["size"] is not None and maxsize.get(m, 0) - it["size"] >= 2
        law = LAW.get(m, HIGHER.get(m))
        if law is not None and not demoted:
            r = law
            same = next((e for e in reversed(stack) if e[2] == s), None)
            if stack and r < stack[-1][0] and deeper(ind):
                r = sibling_or_child(s)
            elif same and same[0] > r and ind is not None and same[3] is not None and abs(ind - same[3]) < TOL:
                # 거꾸로 놓인 번호(① 아래 1.)의 다음 형제(2., 3.)는 같은 자리에 둔다(부산대)
                r = same[0]
        else:
            r = sibling_or_child(s)
        if pending is not None:
            while stack and stack[-1][0] >= r - 0.01:
                stack.pop()
            stack.append((r - 0.01, pending["i"], None, pending.get("indent"))); out[pending["i"]] = r - 0.01; pending = None
        while stack and stack[-1][0] >= r:
            stack.pop()
        stack.append((r, it["i"], s, ind))
        out[it["i"]] = r
    return depth_from_ranks(items, out)


# 출처: research/2026-12-10-structure/run3.py
def appendix_heads(cands):
    """c3 ②: 첫 맨 위 번호 뒤에 나오는 별첨 머리 줄. 2줄 안에 잇달아 나오면 본문 끝의 붙임 목록이라 뺀다."""
    first = next((it["i"] for it in cands if fixed_label(it) is None and (LAW.get(it["marker"]) == 0 or it["marker"] in HIGHER)), None)
    if first is None:
        return []
    hs = [it["i"] for it in cands if it["i"] > first and (it["marker"] == "별첨" or APPX4.match(it["text"]))]
    return [h for k, h in enumerate(hs) if not ((k > 0 and h - hs[k - 1] <= 2) or (k + 1 < len(hs) and hs[k + 1] - h <= 2))]


# 출처: research/2026-12-10-structure/run3.py
def c3(items, variant):
    cands = [it for it in items if it["marker"]]
    heads = appendix_heads(cands)
    cut = heads[0] if heads else len(items)
    b = body_start([it for it in cands if it["i"] < cut], cut, by_size=True)
    pre = [it for it in items if b is not None and it["i"] < b]
    body = [it for it in items if b is None or it["i"] >= b]
    out = {}
    if variant == "B":
        for it in pre:
            if it["marker"]:
                out[it["i"]] = fixed_label(it) or "본문"
    elif variant in ("C", "E"):
        out.update({k: v + 1 if isinstance(v, int) else v for k, v in c0v4(pre, notes=variant == "E").items()})
    else:
        out.update(c0v4(pre))
    if variant == "E" and heads:
        out.update(c0v4([it for it in body if it["i"] < heads[0]], notes=True))
        for h, nxt_h in zip(heads, heads[1:] + [len(items)]):
            out[h] = "별첨머리"
            seg = [it for it in body if h < it["i"] < nxt_h]
            out.update({k: v + 2 if isinstance(v, int) else v for k, v in c0v4(seg, notes=True).items()})
        return out
    out.update(c0v4(body, notes=variant == "E"))
    return out


# 출처: research/2026-12-10-structure/run3.py
def depth_from_ranks(items, ranks):
    stack, res = [], {}
    for it in items:
        if it["i"] not in ranks:
            continue
        v = ranks[it["i"]]
        if isinstance(v, str):
            res[it["i"]] = v; continue
        while stack and stack[-1] >= v:
            stack.pop()
        stack.append(v)
        res[it["i"]] = len(stack)
    return res


# 출처: research/2026-12-10-structure/tree3.py
# 공고문 문장은 대개 '~다.', '~함.', '~음.'으로 끝난다. 숫자 사이의 점(2026. 11. 11.)에서 끊지 않으려고 끝 글자를 한글로 묶는다.
SENT_END = re.compile(r"(?<=[가-힣])\.(?=\s+\S|$)")
# '가.', '나.'의 점은 문장 끝이 아니다. 줄 앞 번호 뒤에서부터 끝을 찾는다.
LEAD = re.compile(r"^\s*(?:제\s*\d+\s*[조장절]|[가-하]\s*[.)]|\(\s*[가-하]\s*\)|\d+(?:-\d+)?\s*[.)]|\(\s*\d+\s*\))")


# 출처: research/2026-12-10-structure/tree3.py
def sentences(text):
    t = re.sub(r"\s+", " ", text).strip()
    if not t:
        return []
    parts, last = [], 0
    lead = LEAD.match(t)
    for m in SENT_END.finditer(t, lead.end() if lead else 0):
        parts.append(t[last:m.end()].strip()); last = m.end()
    if last < len(t):
        parts.append(t[last:].strip())
    return [p for p in parts if p]


# 출처: research/2026-12-10-structure/tree3.py (파일 태그 대신 줄 목록을 받게 바꿈)
def build(items, variant="E"):
    """줄 끝에서 문장이 끊긴 PDF 줄과 항목 줄의 이어지는 줄을 모은 뒤에 문장으로 나눈다. 모은 글은 새 항목, 표 칸, 쪽 번호에서 닫는다.
    research에서는 파일 태그를 받아 run3.load로 줄을 읽었다. 여기서는 줄 목록을 바로 받는다."""
    lab = c3(items, variant)  # 성일 결정 bj-261210-75: 시험 3의 원인 넷을 고친 방식
    root = {"id": None, "level": 0, "title": "(문서)", "sents": [], "table": [], "children": []}
    stack, pages, buf = [root], [], []
    if variant == "C":
        pre = {"id": "머리말", "level": 1, "title": "머리말", "sents": [], "table": [], "children": []}
        root["children"].append(pre); stack.append(pre)

    def flush():
        if buf:
            stack[-1]["sents"].extend({"i": buf[0][0], "s": x} for x in sentences(" ".join(t for _, t in buf)))
            buf.clear()

    for it in items:
        v = lab.get(it["i"], "본문") if it["marker"] else "본문"
        if v == "쪽번호":
            pages.append(it["i"]); continue
        if v == "별첨머리":
            flush()
            appx = next((c for c in root["children"] if c["id"] == "별첨"), None)
            if appx is None:
                appx = {"id": "별첨", "level": 1, "title": "별첨", "sents": [], "table": [], "children": []}
                root["children"].append(appx)
            node = {"id": it["i"], "level": 2, "title": it["text"].strip(), "sents": [], "table": [], "children": []}
            appx["children"].append(node)
            stack[:] = [root, appx, node]
            buf.append((it["i"], it["text"])); continue
        if isinstance(v, int):
            flush()
            while stack[-1]["level"] >= v:
                stack.pop()
            node = {"id": it["i"], "level": v, "title": it["text"].strip(), "sents": [], "table": [], "children": []}
            stack[-1]["children"].append(node); stack.append(node)
            buf.append((it["i"], it["text"]))
        elif it.get("in_table"):
            flush()
            stack[-1]["table"].append(it["text"].strip())
        else:
            buf.append((it["i"], it["text"]))
    flush()
    root["children"] = [c for c in root["children"] if c["id"] != "머리말" or c["sents"] or c["table"] or c["children"]]
    return root, pages


# 출처: research/2026-12-10-structure/tree3.py
def walk(n):
    yield n
    for c in n["children"]:
        yield from walk(c)
