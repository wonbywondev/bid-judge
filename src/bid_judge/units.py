"""판정 단위 만들기와 읽기 글. units_of(path, mode, name=None) -> [Unit], mode는 E0, E1, E2(도구는 E1을 쓴다).
c3(structure.py)의 제목·문장 단위와 제목 경로를 그대로 쓰고, 표 부분만 mode에 맞게 바꾼다.
  E0  c3. 표 칸(c3 줄) 하나가 단위 하나다.
  E1  표 행 하나가 단위 하나다. 머리 칸 이름이 확실할 때만 "칸이름: 값 | 칸이름: 값", 아니면 "값 | 값".
  E2  E1에 더해, 한 칸에 기호 줄(•, -, ①, ○, ▶, 1) 등)로 몰아 쓴 규격을 줄마다 단위로 나눈다.
Unit = {id, file, kind(제목/문장/표칸/표행/표줄/그림표), text, raw: [원문 조각], path: [제목 경로],
        table: {t, r, c, name} | None, verbatim: bool | None(그림표)}
research에서는 run3.py를 불러올 때 .env의 API 키를 읽어 그 줄을 바꿔 불러왔다(units2._load_run3). 여기서는 c3 코드를
structure.py로 옮기며 키 읽기를 뺐으므로 그 우회가 없다."""
import bisect
import functools
import time
from pathlib import Path

from . import structure
from . import tables as T
from .docs import sniff


# 출처: research/2026-12-12-selector/units2.py
MODES = ("E0", "E1", "E2")


# 출처: research/2026-12-12-selector/units2.py
class Tagged(str):
    """structure.build(research tree3.build)는 표 칸의 글만 남기고 줄 번호를 버린다. strip()을 거쳐도 줄 번호가 남는 글을 넘겨 c3가 표 칸을 둔 마디를 안다."""

    def __new__(cls, s, i):
        o = super().__new__(cls, s)
        o.i = i
        return o

    def strip(self, *a):
        return Tagged(str.strip(self, *a), self.i)


# 출처: research/2026-12-12-selector/units2.py (run3.load 바꿔치기 없이 structure.build를 부르게 바꿈)
def c3_tree(items):
    if not items:
        return {"id": None, "level": 0, "title": "(문서)", "sents": [], "table": [], "children": []}, []
    tagged = [dict(it, text=Tagged(it["text"], it["i"])) for it in items]
    return structure.build(tagged, "E")


# 출처: research/2026-12-12-selector/units2.py
def walk(n):
    yield n
    for c in n["children"]:
        yield from walk(c)


# 출처: research/2026-12-12-selector/units2.py
def _pdf_point(it, page_sizes):
    w, h = page_sizes[it["page"] - 1]
    x = (it["x0"] + it["x1"]) / 2 * w
    y = it["y"] * h + (it.get("size") or 10) * 0.5
    return x, y


# 출처: research/2026-12-12-selector/units2.py
def _inside(pt, bb, tol=1.0):
    return bb[0] - tol <= pt[0] <= bb[2] + tol and bb[1] - tol <= pt[1] <= bb[3] + tol


# 출처: research/2026-12-12-selector/units2.py
def visual_text(page):
    """글자를 쪽 위 자리 순서로 이은 글. 글자층에 글자가 그려진 순서가 뒤섞인 PDF(연세의료원 공고: '본관층 … 2')는
    find_tables가 자리 순서로 낸 칸 글('본관2층')이 본문 글에 없다. 같은 높이의 글자를 한 줄로 모아 왼쪽부터 잇는다."""
    chars = []
    for b in page.get_text("rawdict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                for ch in sp["chars"]:
                    x0, y0, x1, y1 = ch["bbox"]
                    chars.append(((y0 + y1) / 2, x0, max(y1 - y0, 1.0), ch["c"]))
    chars.sort()
    rows = []
    for c in chars:
        if rows and abs(rows[-1][0] - c[0]) < 0.5 * c[2]:
            rows[-1][1].append(c)
        else:
            rows.append([c[0], [c]])
    return "\n".join("".join(ch[3] for ch in sorted(r[1], key=lambda x: x[1])) for r in rows)


# 출처: research/2026-12-12-selector/units2.py
@functools.lru_cache(maxsize=4)
def parse(path):
    """파일 하나를 한 번만 읽는다(세 mode가 같이 쓴다)."""
    path = Path(path)
    fmt = sniff(path)
    P = {"fmt": fmt, "times": {}}
    t0 = time.perf_counter()
    if fmt in ("xlsx", "xls"):
        P["parsed"] = T.parse(path)
        P["times"]["tables"] = time.perf_counter() - t0
        P["items"] = None
        P["ref"] = T.squash("".join(l for t in P["parsed"]["tables"] for c in t["cells"] for l in c["lines"]))
        P["alt"] = ""
        return P
    # c3 코드는 고치지 않으므로 제어 문자 정리(tables.nfc)를 여기서 같이 한다. 표 파서 쪽 글과 줄 맞추기가 어긋나지 않게 한다
    items = [dict(it, text=T.nfc(it["text"])) for it in structure.items_of3(path)]
    P["times"]["c3_items"] = time.perf_counter() - t0
    t1 = time.perf_counter()
    parsed = T.parse(path)
    P["times"]["tables"] = time.perf_counter() - t1
    tabs = parsed["tables"]
    item2cell, flip = {}, set()
    if fmt in ("hwp", "hwpx"):
        paras = parsed["paras"]
        P["aligned"] = [(p["text"], bool(p["in_table"])) for p in paras] == [(it["text"], bool(it["in_table"])) for it in items]
        if P["aligned"]:
            for i, p in enumerate(paras):
                if p["ctx"] is not None and not tabs[p["ctx"][0]]["frame"]:
                    item2cell[i] = p["ctx"]
                if p["mine"] and not p["in_table"]:
                    flip.add(i)
    else:
        import pymupdf
        doc = pymupdf.open(str(path))
        sizes = [(pg.rect.width, pg.rect.height) for pg in doc]
        P["alt"] = "\x00".join([T.squash("".join(pg.get_text() for pg in doc)),
                                T.squash("".join(pg.get_text(sort=True) for pg in doc)),
                                T.squash("".join(visual_text(pg) for pg in doc))])
        P["aligned"] = True
        by_page = {}
        for t in tabs:
            if not t["frame"]:
                by_page.setdefault(t["page"], []).append(t)
        for it in items:
            if not it.get("page"):
                continue
            pt = _pdf_point(it, sizes)
            tab = next((t for t in by_page.get(it["page"], []) if _inside(pt, t["bbox"])), None)
            if tab is None:
                continue
            cidx = next((k for k, c in enumerate(tab["cells"]) if _inside(pt, c["bbox"])), None)
            item2cell[it["i"]] = (tab["t"], cidx)
            if cidx is not None:
                tab["cells"][cidx]["items"].append(it["i"])
            if not it["in_table"]:
                flip.add(it["i"])
        for pic in parsed["pics"]:
            before = [it["i"] for it in items if it.get("page") and it["page"] <= pic["page"]]
            pic["anchor"] = max(before) if before else None
    P.setdefault("alt", "")
    P.update(items=items, parsed=parsed, item2cell=item2cell, flip=sorted(flip))
    P["ref"] = T.squash("".join(it["text"] for it in items))
    t2 = time.perf_counter()
    P["tree0"], P["pages0"] = c3_tree(items)
    if flip:
        mod = [dict(it, in_table=True) if it["i"] in flip else it for it in items]
        P["tree1"], P["pages1"] = c3_tree(mod)
    else:
        P["tree1"], P["pages1"] = P["tree0"], P["pages0"]
    P["times"]["c3_tree"] = time.perf_counter() - t2
    # c3 문장은 쪽 번호 줄을 건너 이어진다(SH 공고 PDF '공 / - 4 - / 정하게'). 쪽 번호 줄을 뺀 글에도 대어 본다.
    skip = set(P["pages0"]) | set(P["pages1"])
    P["ref_np"] = T.squash("".join(it["text"] for it in items if it["i"] not in skip))
    return P


# 출처: research/2026-12-12-selector/units2.py
def where_found(P, piece):
    """원문 조각이 어디서 맞았는지: 'c3 글', 'c3 글(쪽 번호 뺌)', 'PDF 본문 글', 없으면 None. 공백과 글머리표는 무시한다."""
    s = T.squash(piece)
    if not s or s in P["ref"]:
        return "c3 글"
    if s in P.get("ref_np", ""):
        return "c3 글(쪽 번호 뺌)"
    if s in P["alt"]:
        return "PDF 본문 글(글자층 순서 또는 쪽 위 자리 순서)"
    return None


# 출처: research/2026-12-12-selector/units2.py
def found(P, piece):
    return where_found(P, piece) is not None


# 출처: research/2026-12-12-selector/units2.py
def _pic_text(name, pic):
    if pic.get("page"):
        return (f"[그림 표: 사람 확인 필요, 파일 {name}, {pic['page']}쪽: 글 {pic['chars']}자, 그림이 쪽의 {int(pic['cover'] * 100)}%를 덮음. "
                f"표인지 가리지 않았다]")
    return f"[그림 표: 사람 확인 필요, 파일 {name}, 그림 {pic['name']} {pic['w']}×{pic['h']}. 표인지 가리지 않았다]"


# 출처: research/2026-12-12-selector/units2.py
def _pics(P):
    """큰 그림(tables.big_picture)과 글이 거의 없는 PDF 쪽. PDF는 잇단 쪽을 하나로 묶는다."""
    pics = P["parsed"]["pics"]
    if P["fmt"] != "pdf":
        return [p for p in pics if T.big_picture(p["w"], p["h"])]
    out = []
    for p in pics:
        if out and out[-1]["page_to"] == p["page"] - 1:
            out[-1]["page_to"] = p["page"]
            continue
        out.append(dict(p, page_to=p["page"]))
    for p in out:
        if p["page_to"] != p["page"]:
            p["text_override"] = (f"[그림 표: 사람 확인 필요, {p['page']}~{p['page_to']}쪽은 글이 거의 없고 그림이 쪽을 덮음(스캔이나 그림 표). "
                                  f"표인지 가리지 않았다]")
    return out


# 출처: research/2026-12-12-selector/units2.py
class Builder:
    def __init__(self, P, mode, name):
        self.P, self.mode, self.name = P, mode, name
        self.tabs = P["parsed"]["tables"]
        self.out = []
        self.done = set()
        self._rows = {}

    def add(self, kind, text, raw, path, table=None):
        v = None if kind == "그림표" else all(found(self.P, x) for x in raw)
        self.out.append({"id": None, "file": self.name, "kind": kind, "text": text, "raw": raw, "path": list(path),
                         "table": table, "verbatim": v})

    def rows(self, t):
        if t not in self._rows:
            self._rows[t] = T.rows_of(self.tabs[t])
        return self._rows[t]

    def prefix(self, t):
        """칸 안에 든 표는 위 표의 어느 행 것인지 잃는다. 위 행의 짧은 칸(행 이름) 하나를 앞에 붙인다."""
        par = self.tabs[t]["parent"]
        if par is None or self.tabs[par[0]]["frame"]:
            return ""
        rows, _ = self.rows(par[0])
        pc = self.tabs[par[0]]["cells"][par[1]]
        for row in rows:
            if pc["r"] <= row["r"] < pc["r"] + pc["rs"]:
                lab = next((c for c in row["cells"] if c["k"] != par[1] and len("".join(c["lines"])) <= 30), None)
                if lab:
                    return f"[{' '.join(lab['lines']).strip()}] "
        return ""

    def table(self, t, path):
        rows, head = self.rows(t)
        named, pre = head is not None, self.prefix(t)
        for row in rows:
            splits = {}
            if self.mode == "E2":
                splits = {c["k"]: T.split_cell(c["lines"]) for c in row["cells"] if not c["inherited"]}
            if not any(splits.values()):
                self.add("표행", pre + T.render_row(row, named), [l for c in row["cells"] for l in c["lines"]], path,
                         {"t": t, "r": row["r"]})
                continue
            rest = [c for c in row["cells"] if not splits.get(c["k"])]
            ctx = [c for c in rest if len("".join(c["lines"])) <= 40]
            if len(ctx) < len(rest):
                self.add("표행", pre + " | ".join(T.render_cell(c, named) for c in rest),
                         [l for c in rest for l in c["lines"]], path, {"t": t, "r": row["r"]})
            ctx_text = " | ".join(T.render_cell(c, named) for c in ctx)
            ctx_raw = [l for c in ctx for l in c["lines"]]
            for c in row["cells"]:
                for piece in splits.get(c["k"]) or []:
                    body = " > ".join(piece["parents"] + ["\n".join(piece["lines"])])
                    seg = f"{c['name']}: {body}" if named and c["name"] else body
                    self.add("표줄", pre + (f"{ctx_text} | " if ctx_text else "") + seg,
                             ctx_raw + piece["parents"] + piece["lines"], path,
                             {"t": t, "r": row["r"], "c": c["c"], "name": c["name"] if named else None})

    def cell_info(self, i):
        m = self.P["item2cell"].get(i)
        if m is None or m[1] is None:
            return {"t": m[0], "r": None, "c": None} if m else None
        cell = self.tabs[m[0]]["cells"][m[1]]
        return {"t": m[0], "r": cell["r"], "c": cell["c"]}

    def run(self):
        P = self.P
        if P["items"] is None:
            for tab in self.tabs:
                path = [tab["sheet"]]
                if self.mode == "E0":
                    for c in tab["cells"]:
                        self.add("표칸", T.cell_text(c), list(c["lines"]), path, {"t": tab["t"], "r": c["r"], "c": c["c"]})
                else:
                    self.table(tab["t"], path)
            return self.out
        root = P["tree0"] if self.mode == "E0" else P["tree1"]
        # 그림을 둔 마디: 그림 바로 앞 줄이 들어간 마디
        marks = []
        for n in walk(root):
            if isinstance(n["id"], int):
                marks.append((n["id"], id(n)))
            marks += [(s["i"], id(n)) for s in n["sents"]]
            marks += [(x.i, id(n)) for x in n["table"]]
        marks.sort()
        keys = [m[0] for m in marks]
        node_pics = {}
        for pic in _pics(P):
            a = pic["anchor"]
            k = bisect.bisect_right(keys, a) - 1 if a is not None else -1
            node_pics.setdefault(marks[k][1] if k >= 0 else id(root), []).append(pic)

        def rec(n, trail):
            title = n["title"] if n["id"] is not None else None
            here = trail + ([str(title)] if title else [])
            for k, s in enumerate(n["sents"]):
                head = bool(title) and k == 0
                self.add("제목" if head else "문장", s["s"], [s["s"]], trail if head else here)
            for x in n["table"]:
                m = P["item2cell"].get(x.i)
                if self.mode == "E0" or m is None or self.tabs[m[0]]["frame"]:
                    self.add("표칸", str(x), [str(x)], here, self.cell_info(x.i))
                elif m[0] not in self.done:
                    self.done.add(m[0])
                    self.table(m[0], here)
            for pic in node_pics.get(id(n), []):
                self.add("그림표", pic.get("text_override") or _pic_text(self.name, pic), [], here)
            for c in n["children"]:
                rec(c, here)

        rec(root, [])
        return self.out


# 출처: research/2026-12-12-selector/units2.py
def units_of(path, mode, name=None):
    assert mode in MODES, mode
    P = parse(str(path))
    out = Builder(P, mode, name or Path(path).name).run()
    for k, u in enumerate(out, 1):
        u["id"] = f"u{k:04d}"
    return out


# 출처: research/2026-12-12-selector/build_units.py
# ---- 읽기 글 ----
def md_cell(lines):
    return "<br>".join(l.replace("|", "\\|") for l in lines)


# 출처: research/2026-12-12-selector/build_units.py
def md_table(tab):
    cells = tab["cells"]
    grid = T.grid_of(cells)
    if not grid:
        return []
    head = T.header_of(cells, grid)
    nc = len(grid[0])
    out = []
    first = 0
    if head:
        for r in range(head[0]):
            k = grid[r][0]
            if k is not None and cells[k]["r"] == r:
                out.append(md_cell(cells[k]["lines"]))
        first = head[0] + head[1]
        names = [head[2].get(c, "").replace("|", "\\|") for c in range(nc)]
    else:
        names = [f"칸{c + 1}" for c in range(nc)]
    out.append("| " + " | ".join(names) + " |")
    out.append("|" + "---|" * nc)
    for r in range(first, len(grid)):
        vals = []
        for c in range(nc):
            k = grid[r][c]
            vals.append(md_cell(cells[k]["lines"]) if k is not None and cells[k]["r"] == r and cells[k]["c"] == c else "")
        if any(vals):
            out.append("| " + " | ".join(vals) + " |")
    return out


# 출처: research/2026-12-12-selector/build_units.py
def read_doc(d):
    """문서 하나를 원문 순서대로 쓴다. 제목은 c3(E1·E2 나무)가 제목으로 본 줄, 표는 이 파서의 표, 그림 표는 표시만."""
    P = parse(d["path"])
    tabs = P["parsed"]["tables"]
    lines = [f"## 파일: {d['name']}", ""]
    if P["items"] is None:
        for tab in tabs:
            lines += [f"### 시트: {tab['sheet']}", ""] + md_table(tab) + [""]
        return lines
    heads = {n["id"]: n["level"] for n in walk(P["tree1"]) if isinstance(n["id"], int)}
    pages = set(P["pages1"])
    pics = {}
    for pic in _pics(P):
        pics.setdefault(pic["anchor"], []).append(pic)
    for pic in pics.get(None, []):
        lines.append(pic.get("text_override") or _pic_text(d["name"], pic))
    flip = set(P["flip"])
    done = set()
    for it in P["items"]:
        i = it["i"]
        m = P["item2cell"].get(i)
        in_table = (it["in_table"] or i in flip) and m is not None and not tabs[m[0]]["frame"]
        if in_table:
            if m[0] not in done:
                done.add(m[0])
                par = tabs[m[0]]["parent"]
                cap = []
                if par is not None and not tabs[par[0]]["frame"]:
                    pc = tabs[par[0]]["cells"][par[1]]
                    cap = [f"(위 표의 {pc['r'] + 1}행 {pc['c'] + 1}열 칸 안에 든 표)"]
                lines += [""] + cap + md_table(tabs[m[0]]) + [""]
        elif i in pages:
            pass
        elif i in heads:
            lines.append("#" * min(heads[i] + 2, 6) + " " + it["text"].strip())
        else:
            lines.append(it["text"])
        for pic in pics.get(i, []):
            lines.append(pic.get("text_override") or _pic_text(d["name"], pic))
    return lines


def notice_units(docs, mode="E1"):
    """공고 하나의 쓰는 문서마다 단위를 만들고 공고 전체로 번호를 다시 매긴다(research build_units.build_side와 같은 번호).
    한 문서가 실패해도 나머지는 만들고, 실패는 문서마다 errors에 남긴다."""
    units, errors = [], []
    for d in docs:
        if not d["use"]:
            continue
        try:
            units += units_of(d["path"], mode, d["name"])
        except Exception as e:  # noqa: BLE001  문서 하나의 읽기 실패가 공고 전체를 막지 않게 한다
            errors.append({"name": d["name"], "error": f"{type(e).__name__}: {e}"})
    for k, u in enumerate(units, 1):
        u["id"] = f"u{k:04d}"
    return units, errors


# 출처: research/2026-12-12-selector/build_units.py (write_read, 파일에 쓰지 않고 글을 돌려주게 바꿈)
def read_text(head, docs):
    out = [f"# {head} 읽기 글", "",
           "- 이 글은 첨부 문서의 글을 고치거나 요약하지 않고 원문 순서대로 옮긴 것이다(띄어쓰기도 원문대로). 쪽 번호 줄은 뺐다.",
           "- `###` 이하로 시작하는 줄은 문서 짜임 코드(c3)가 제목으로 본 줄이다. `#` 기호는 원문에 없다.",
           "- 표는 행 단위 마크다운 표다. 칸 안 줄바꿈은 `<br>`, 칸 글의 `|`는 `\\|`로 적었다. 합친 칸은 첫 자리에만 글을 쓰고 가려진 자리는 비웠다.",
           "  머리 행을 확실히 알 때만 그 칸 이름을 표 머리로 쓰고, 아니면 머리를 `칸1`, `칸2`…로 적었다(`칸N`은 원문에 없다).",
           "- `[그림 표: …]`는 큰 그림이나 글이 거의 없는 쪽이 있다는 표시다. 그림 속 글은 읽지 않았다.",
           ""]
    for d in docs:
        if not d["use"]:
            continue
        try:
            out += read_doc(d)
        except Exception as e:  # noqa: BLE001
            out += [f"## 파일: {d['name']}", "", f"[읽기 실패: {type(e).__name__}: {e}]"]
        out.append("")
    skipped = [d for d in docs if not d["use"]]
    if skipped:
        out += ["## 쓰지 않은 문서", ""] + [f"- {d['name']}: {d['why']}" for d in skipped]
    return "\n".join(out) + "\n"
