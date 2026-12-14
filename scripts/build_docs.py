"""제출 문서(docs/*.md)를 HTML과 A4 PDF로 만든다. PDF는 같은 HTML을 인쇄 모양으로 찍은 것이라, PDF 쪽수가 곧 제출 분량이다.
인자가 없으면 제출 문서 셋과 첫 화면(docs/index.html)을 만든다.
  DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run --no-project --with weasyprint --with markdown python -I scripts/build_docs.py [docs/x.md ...]"""
import html as H
import json
import sys
from pathlib import Path

import markdown
import weasyprint

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/wonbywondev/bid-judge"
DOCS = [("report.md", "결과 보고서", "과제 1 · A4 3장 이내"),
        ("task2-gpu.md", "사내 GPU를 이렇게 쓰자", "과제 2 · A4 1~2장"),
        ("task3-sales.md", "첫 유료 고객 10곳", "과제 3 · A4 1장"),
        ("judge-model.md", "판정 모델 부록", "판정 모델 실험과 단계별 LoRA 학습")]

# 인쇄 모양은 분량을 잰 기존 PDF 모양 그대로 둔다. 화면 모양만 따로 키운다.
CSS = """
@page { size: A4; margin: 16mm 16mm 15mm 16mm; @bottom-center { content: counter(page) " / " counter(pages); font-size: 8pt; color: #888; } }
body { font-family: 'Apple SD Gothic Neo', 'Malgun Gothic', 'Noto Sans KR', sans-serif; color: #111; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #bbb; vertical-align: top; text-align: left; }
th { background: #f2f2f2; }
code { font-family: Menlo, Consolas, monospace; }
a { color: #1d5fbf; }
@media print {
  body { font-size: 9.4pt; line-height: 1.5; }
  nav, .foot { display: none; }
  h1 { font-size: 15pt; margin: 0 0 4pt; }
  h2 { font-size: 11.5pt; margin: 11pt 0 3pt; border-bottom: 1px solid #ccc; padding-bottom: 1pt; }
  p { margin: 3pt 0; }
  ul, ol { margin: 2pt 0; padding-left: 14pt; }
  li { margin: 1.5pt 0; }
  table { margin: 4pt 0; font-size: 8.6pt; }
  th, td { padding: 2pt 4pt; }
  code { font-size: 8.4pt; }
}
@media screen {
  body { margin: 0; background: #eef0f3; font-size: 15px; line-height: 1.75; }
  nav { position: sticky; top: 0; background: #fff; border-bottom: 1px solid #dde1e6; padding: 10px 20px; display: flex;
        gap: 18px; flex-wrap: wrap; font-size: 14px; z-index: 1; }
  nav a { text-decoration: none; color: #333; } nav a.on { color: #1d5fbf; font-weight: 700; }
  nav .r { margin-left: auto; }
  main { max-width: 860px; margin: 28px auto; background: #fff; padding: 44px 52px; border-radius: 10px;
         box-shadow: 0 1px 3px rgba(0,0,0,.08); }
  h1 { font-size: 26px; line-height: 1.35; margin: 0 0 8px; }
  h2 { font-size: 19px; margin: 34px 0 8px; padding-bottom: 5px; border-bottom: 1px solid #e3e6ea; }
  main table { display: block; overflow-x: auto; font-size: 13.5px; line-height: 1.55; margin: 12px 0; }
  main table { word-break: keep-all; } main th, main td { min-width: 3.4em; }
  th, td { padding: 6px 9px; border-color: #d5d9de; }
  code { font-size: 13px; background: #f3f4f6; padding: 1px 4px; border-radius: 4px; }
  li { margin: 4px 0; }
  .foot { max-width: 860px; margin: 0 auto 40px; font-size: 13px; color: #666; padding: 0 8px; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; margin: 18px 0; }
  .card { border: 1px solid #dde1e6; border-radius: 10px; padding: 16px 18px; }
  .card h3 { margin: 0 0 4px; font-size: 17px; } .card .meta { color: #666; font-size: 13px; }
  @media (max-width: 640px) { main { padding: 26px 20px; margin: 0; border-radius: 0; } }
  pre { background: #f3f4f6; padding: 12px 14px; border-radius: 8px; overflow-x: auto; font-size: 13px; line-height: 1.6; }
  pre code { background: none; padding: 0; }
  .byline { color: #666; font-size: 14px; margin: 0 0 14px; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 22px 0; }
  .tile { border: 1px solid #dde1e6; border-radius: 10px; padding: 14px 16px; }
  .tile b { display: block; font-size: 22px; line-height: 1.3; margin-bottom: 4px; }
  .tile span { display: block; font-size: 13px; line-height: 1.5; color: #555; }
  details.days { margin: 10px 0 0; } details.days summary { cursor: pointer; color: #444; font-size: 14px; }
  @media (min-width: 1380px) {
    .toc { position: fixed; top: 64px; left: calc(50% - 676px); width: 180px; box-sizing: border-box; max-height: calc(100% - 90px);
           overflow-y: auto; flex-direction: column; flex-wrap: nowrap; gap: 4px; font-size: 13px; line-height: 1.45; padding: 12px 14px; }
    .toc a.on { font-weight: 700; color: #1d5fbf; }
  }
  .demo-frame { width: 100%; height: 900px; border: 1px solid #dde1e6; border-radius: 10px; display: block; margin: 14px 0 4px; }
  details.video { margin: 12px 0 22px; } details.video summary { cursor: pointer; font-weight: 600; }
  details.video video { width: 100%; border-radius: 8px; margin-top: 8px; background: #000; }
  .toc { background: #f6f7f9; border-radius: 10px; padding: 12px 16px; font-size: 14px; display: flex; flex-wrap: wrap; gap: 6px 16px; }
  .toc b { width: 100%; } .toc a { text-decoration: none; }
  h2[id] { scroll-margin-top: 60px; }
  .funnel { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin: 14px 0; }
  .funnel div { background: #eef3fb; border-radius: 8px; padding: 10px 12px; }
  .funnel div:nth-child(2) { background: #e2ebf8; } .funnel div:nth-child(3) { background: #d5e3f6; }
  .funnel div:nth-child(4) { background: #c7daf3; }
  .funnel b, .flow b { display: block; font-size: 17px; } .funnel span, .flow span { font-size: 13px; line-height: 1.5; color: #444; }
  .flow { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; margin: 14px 0; counter-reset: st; }
  .flow .step { border: 1px solid #c9d6ea; border-top: 4px solid #1d5fbf; border-radius: 8px; padding: 10px 12px; }
  .flow .step b { font-size: 15px; }
  .sample { border: 1px solid #c9d6ea; border-radius: 12px; padding: 18px 22px; margin: 16px 0; background: #fbfcfe; }
  .sample.warn { border-color: #e6cf9c; background: #fffcf4; }
  .shead { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
  .shead b { display: block; font-size: 17px; } .shead span { font-size: 13px; color: #666; }
  .pills { display: flex; flex-wrap: wrap; gap: 6px; align-items: flex-start; }
  .pill { display: inline-block; font-size: 12.5px; padding: 2px 10px; border-radius: 999px; background: #eceff3; color: #333 !important; }
  .pill.ok { background: #e3f4e8; color: #1e6b37 !important; } .pill.no { background: #fbe7e7; color: #9b2c2c !important; }
  .pill.mid { background: #fdf1d8; color: #87560c !important; }
  .cap { font-weight: 700; margin: 16px 0 4px; font-size: 14.5px; }
  .lead { font-size: 16.5px; line-height: 1.8; }
  .hero { border: 1px solid #dde1e6; border-radius: 12px; padding: 18px 22px; margin: 20px 0; }
  .claim { font-size: 19px; font-weight: 700; line-height: 1.6; margin: 0 0 14px; }
  .tiles .tile b { font-size: 19px; } .tiles { grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); }
  .gate { display: grid; gap: 12px; }
  .grow { display: grid; grid-template-columns: 210px 1fr; gap: 12px; align-items: center; }
  .grow .gl b { display: block; font-size: 15px; } .grow .gl span { font-size: 13px; color: #555; }
  .cells { display: flex; flex-wrap: wrap; gap: 4px; }
  .cell { width: 26px; height: 26px; border-radius: 5px; border: 2px solid; box-sizing: border-box; display: flex;
          align-items: center; justify-content: center; font-size: 16px; font-weight: 700; line-height: 1; }
  .cell.OK { background: #e3f4e8; border-color: #8cc59f; } .cell.PROVISIONAL { background: #fdf1d8; border-color: #dfb565; }
  .cell.BLOCKED { background: #fbe7e7; border-color: #e0a3a3; }
  .cell.x { background: #1f2933; border-color: #1f2933; color: #fff; }
  .gnote { font-size: 13px; color: #555; margin: 10px 0 0; }
  .basis { display: grid; grid-template-columns: 1fr 24px 1fr 24px 1fr; gap: 6px; margin: 14px 0; align-items: stretch; }
  .bcol { display: flex; flex-direction: column; gap: 8px; } .bh { font-weight: 700; margin: 0; font-size: 14px; color: #1d5fbf; }
  .bcard { border: 1px solid #dde1e6; border-radius: 8px; padding: 9px 11px; flex: 1; }
  .bcard b { display: block; font-size: 14.5px; } .bcard span { font-size: 12.5px; line-height: 1.5; color: #555; display: block; }
  .barrow { align-self: center; text-align: center; color: #888; font-size: 20px; }
  @media (max-width: 720px) { .basis { grid-template-columns: 1fr; } .barrow { transform: rotate(90deg); } .grow { grid-template-columns: 1fr; } }
  .bars { margin: 8px 0 12px; display: grid; gap: 6px; }
  .brow { display: grid; grid-template-columns: 250px 1fr 92px; gap: 10px; align-items: center; font-size: 14px; }
  .brow i { font-style: normal; font-size: 12px; color: #777; margin-left: 4px; }
  .bt { background: #eef0f3; border-radius: 4px; height: 14px; position: relative; overflow: hidden; }
  .bf { position: absolute; left: 0; top: 0; bottom: 0; background: #a9bfdf; border-radius: 0 4px 4px 0; }
  .brow.em .bf { background: #1d5fbf; } .brow.em .bl { font-weight: 700; }
  .bv { font-variant-numeric: tabular-nums; } .bv small { color: #777; }
  @media (max-width: 640px) { .brow { grid-template-columns: 1fr 70px; } .brow .bt { grid-column: 1 / -1; grid-row: 2; } }
  .stack { margin: 8px 0 14px; display: grid; gap: 8px; }
  .srow { display: grid; grid-template-columns: 150px 1fr; gap: 10px; align-items: center; font-size: 14px; }
  .st { display: flex; height: 26px; border-radius: 5px; overflow: hidden; gap: 2px; }
  .sg { display: flex; align-items: center; padding: 0 6px; font-size: 12.5px; white-space: nowrap; overflow: hidden; color: #fff; }
  .s1 { background: #1d5fbf; } .s2 { background: #5b86c9; } .s3 { background: #a9bfdf; }
  .c1 { background: #6b7280; } .c2 { background: #8a919c; } .c3 { background: #a7adb6; } .c4, .c5, .c6 { background: #c9cdd3; }
  .note { font-size: 13px; color: #666; margin: 2px 0 0; }
  .tsvg { width: 100%; height: auto; max-width: 760px; display: block; }
  .fig { margin: 14px 0 6px; } .flow-svg { width: 100%; height: auto; display: block; }
  .figcap { font-size: 13.5px; color: #555; margin: 2px 0 12px; }
}
@media print {
  /* 막대 그림은 인쇄에도 보인다. 결과 보고서는 A4 3장에 맞추려고 글자와 간격을 조금 줄인다 */
  body.report { font-size: 9.2pt; line-height: 1.4; } body.report .bars { break-inside: avoid; } body.report li { margin: 1pt 0; } body.report p { margin: 2pt 0; } body.report h2 { margin-top: 7pt; } body.report table { font-size: 8.4pt; }
  .bars { margin: 3pt 0 2pt; }
  .brow { display: flex; align-items: center; font-size: 8.4pt; line-height: 1.3; margin: 1.5pt 0; }
  .brow .bl { width: 58mm; flex: none; } .brow i { font-style: normal; font-size: 7.6pt; color: #777; margin-left: 3pt; }
  .brow .bt { flex: 1; height: 7pt; background: #eef0f3; border-radius: 2pt; position: relative; overflow: hidden; margin: 0 6pt; }
  .brow .bf { position: absolute; left: 0; top: 0; bottom: 0; background: #a9bfdf; }
  .brow.em .bf { background: #1d5fbf; } .brow.em .bl { font-weight: 700; }
  .brow .bv { width: 20mm; flex: none; }
}
@media print {
  .screen-only { display: none; }
  .fig { margin: 5pt 0 2pt; } .flow-svg { width: 100%; height: auto; display: block; }
  .figcap { font-size: 8pt; color: #555; margin: 0 0 4pt; }
  td:first-child, th:first-child { min-width: 5.2em; }
  tr { break-inside: avoid; }
}
"""


def nav(current):
    items = [f'<a href="index.html"{" class=on" if current == "index" else ""}>처음</a>']
    for md, title, _ in DOCS:
        stem = Path(md).stem
        items.append(f'<a href="{stem}.html"{" class=on" if current == stem else ""}>{H.escape(title)}</a>')
    items.append(f'<a class="r" href="{REPO}">저장소</a>')
    if current != "index":
        items.append(f'<a href="{current}.pdf">PDF</a>')
    return "<nav>" + "".join(items) + "</nav>"


# 첫 화면은 길어서, 넓은 화면에서는 목차를 옆에 고정하고 지금 읽는 절을 굵게 보인다
SPY = """<script>(() => {
  const links = [...document.querySelectorAll('.toc a[href^="#"]')];
  const secs = links.map(a => document.getElementById(a.getAttribute('href').slice(1))).filter(Boolean);
  const on = () => { let cur = secs[0];
    for (const h of secs) if (h.getBoundingClientRect().top < 120) cur = h;
    links.forEach(a => a.classList.toggle('on', cur && a.getAttribute('href') === '#' + cur.id)); };
  addEventListener('scroll', on, {passive: true}); on();
})();</script>"""


def page(title, body, current):
    return (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{H.escape(title)}</title>'
            f"<style>{CSS}</style></head><body class='{current}'>{nav(current)}<main>{body}</main>"
            f'<div class="foot">원성일 · 일렉테리어 AI 프로블럼 솔버 과제 · 2026-12-14</div>{SPY if current == "index" else ""}</body></html>')


def build(src):
    md = fill(src.read_text())
    title = md.splitlines()[0].lstrip("# ").strip()
    doc = page(title, markdown.markdown(md, extensions=["tables", "md_in_html"]), src.stem)
    src.with_suffix(".html").write_text(doc)
    pdf = weasyprint.HTML(string=doc, base_url=str(src.parent)).render()
    pdf.write_pdf(src.with_suffix(".pdf"))
    print(src.with_suffix(".html"), src.with_suffix(".pdf"), len(pdf.pages), "pages")
    return len(pdf.pages)



GATES = [("OK", "OK", "재검토 신호 없이 확정"), ("PROVISIONAL", "PROVISIONAL", "재검토 신호가 있어 사람이 봄"),
         ("BLOCKED", "BLOCKED", "인용이 원문과 어긋나 자동으로 쓰지 않음")]


def fig_gate(rows):
    """칸 하나가 공고 하나. 강조는 정답과 다른 판정(×) 하나에만 둔다(샘플_ztd에서 원칙판이 이긴 방식)."""
    out = []
    for key, name, what in GATES:
        g = sorted((r for r in rows if r["gate"] == key), key=lambda r: r["ok"])
        wrong = sum(not r["ok"] for r in g)
        cells = "".join(
            f'<span class="cell {key}{"" if r["ok"] else " x"}" title="{r["no"]} · 도구 {H.escape(r["label"])} · '
            f'정답 {H.escape(r["gold"])} · {r["seconds"]}초">{"" if r["ok"] else "×"}</span>' for r in g)
        out.append(f'<div class="grow"><div class="gl"><b>{name} {len(g)}건</b><span>{what} · 정답과 다름 {wrong}건</span></div>'
                   f'<div class="cells">{cells}</div></div>')
    return ('<div class="gate">' + "".join(out) + '</div><p class="gnote">칸 하나가 공고 하나입니다. '
            '<b>×</b>는 도구 판정이 정답과 다른 공고이고, 칸에 마우스를 올리면 공고번호와 판정이 보입니다.</p>')


def fig_time(rows):
    """30건의 처리 시간을 점으로 찍고, 중앙값과 100초 기준선을 긋는다."""
    W, L, R, top = 760, 30, 730, 20
    x = lambda v: L + (R - L) * v / 120
    pts, stacks = [], {}
    for r in sorted(rows, key=lambda r: r["seconds"]):
        b = round(r["seconds"] / 4)
        k = stacks.get(b, 0); stacks[b] = k + 1
        cy = 78 - k * 13
        over = r["seconds"] > 100
        pts.append(f'<circle cx="{x(r["seconds"]):.1f}" cy="{cy}" r="5.5" fill="{"#1f2933" if over else "#a9bfdf"}" '
                   f'stroke="#fff" stroke-width="1.5"><title>{r["no"]} · {r["seconds"]}초</title></circle>')
    med = sorted(r["seconds"] for r in rows)[len(rows) // 2 - 1: len(rows) // 2 + 1]
    m = sum(med) / 2
    ticks = "".join(f'<line x1="{x(t):.1f}" y1="88" x2="{x(t):.1f}" y2="92" stroke="#999"/>'
                    f'<text x="{x(t):.1f}" y="106" font-size="12" text-anchor="middle" fill="#666">{t}초</text>'
                    for t in range(0, 121, 20))
    return (f'<svg class="tsvg" viewBox="0 0 {W} 112" role="img" aria-label="공고 30건의 처리 시간">'
            f'<line x1="{L}" y1="88" x2="{R}" y2="88" stroke="#bbb"/>{ticks}'
            f'<line x1="{x(m):.1f}" y1="{top}" x2="{x(m):.1f}" y2="88" stroke="#1d5fbf" stroke-width="1.5"/>'
            f'<text x="{x(m) + 5:.1f}" y="{top + 2}" font-size="12.5" fill="#1d5fbf">중앙값 {m:.0f}초</text>'
            f'<line x1="{x(100):.1f}" y1="{top}" x2="{x(100):.1f}" y2="88" stroke="#1f2933" stroke-dasharray="4 3"/>'
            f'<text x="{x(100) - 5:.1f}" y="{top + 2}" font-size="12.5" fill="#1f2933" text-anchor="end">100초</text>'
            + "".join(pts) + '</svg>')


# 흐름도는 mermaid 대신 직접 그린다. 칠은 "코드가 하는 일" 하나에만 두고 AI 단계는 테두리만 둔다
# (샘플_ztd: 강조는 하나에만). weasyprint가 SVG를 그대로 그려서 HTML과 PDF가 같은 그림이 된다.
KIND = {"code": ("#e8f0fc", "#1d5fbf", 1.6), "ai": ("#fff", "#8a94a0", 1.3), "io": ("#f3f4f6", "#d0d5db", 1)}


def _box(n):
    fill, stroke, sw = KIND[n["kind"]]
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    lines = [(n["title"], 13.5, 700, "#15191e")] + [(s, 11, 400, "#5f6b77" if s.startswith("AI ·") else "#3d4650")
                                                    for s in n.get("sub", [])]
    total = sum(sz * 1.32 for _, sz, _, _ in lines)
    ty = y + (h - total) / 2
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>']
    for text, sz, wt, col in lines:
        ty += sz * 1.32
        out.append(f'<text x="{x + w / 2}" y="{ty - sz * 0.3:.1f}" font-size="{sz}" font-weight="{wt}" fill="{col}" '
                   f'text-anchor="middle">{H.escape(text)}</text>')
    return "".join(out)


def svg_flow(nodes, edges, W, Hh, heads=(), legend=True, label="흐름도"):
    """nodes: id, x, y, w, h, title, sub, kind. edges: (출발, 도착, 글). 오른쪽 가운데에서 왼쪽 가운데로 곡선을 잇는다."""
    N = {n["id"]: n for n in nodes}
    paths = []
    for a, b, *lab in edges:
        s, t = N[a], N[b]
        if abs(s["x"] - t["x"]) < 5:   # 같은 열이면 아래로
            x1, y1, x2, y2 = s["x"] + s["w"] / 2, s["y"] + s["h"], t["x"] + t["w"] / 2, t["y"]
            d = f"M{x1},{y1} L{x2},{y2 - 1}"
        else:
            x1, y1, x2, y2 = s["x"] + s["w"], s["y"] + s["h"] / 2, t["x"], t["y"] + t["h"] / 2
            dx = (x2 - x1) * 0.5
            d = f"M{x1},{y1} C{x1 + dx},{y1} {x2 - dx},{y2} {x2 - 1},{y2}"
        paths.append(f'<path d="{d}" fill="none" stroke="#9aa5b1" stroke-width="1.4" marker-end="url(#ah)"/>')
        if lab and lab[0]:
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
            tw = len(lab[0]) * 10 + 6
            paths.append(f'<rect x="{lx - tw / 2:.1f}" y="{ly - 9:.1f}" width="{tw:.1f}" height="16" rx="4" fill="#fff"/>'
                         f'<text x="{lx:.1f}" y="{ly + 3:.1f}" font-size="10" fill="#5f6b77" text-anchor="middle">'
                         f'{H.escape(lab[0])}</text>')
    hd = "".join(f'<text x="{x}" y="11" font-size="11" font-weight="700" fill="#8a94a0" text-anchor="middle">{H.escape(t)}</text>'
                 for x, t in heads)
    lg = ""
    if legend:
        y = Hh - 9
        lg = (f'<rect x="{W - 262}" y="{y - 10}" width="14" height="12" rx="3" fill="{KIND["code"][0]}" stroke="{KIND["code"][1]}" stroke-width="1.4"/>'
              f'<text x="{W - 243}" y="{y}" font-size="11" fill="#3d4650">코드가 하는 일</text>'
              f'<rect x="{W - 150}" y="{y - 10}" width="14" height="12" rx="3" fill="#fff" stroke="{KIND["ai"][1]}" stroke-width="1.3"/>'
              f'<text x="{W - 131}" y="{y}" font-size="11" fill="#3d4650">AI(LLM)가 하는 일</text>')
    return (f'<div class="fig"><svg class="flow-svg" viewBox="0 0 {W} {Hh}" role="img" aria-label="{H.escape(label)}" '
            f'font-family="Apple SD Gothic Neo, Malgun Gothic, Noto Sans KR, sans-serif" xmlns="http://www.w3.org/2000/svg">'
            '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
            '<path d="M0,0 L10,5 L0,10 z" fill="#9aa5b1"/></marker></defs>'
            + hd + "".join(paths) + "".join(_box(n) for n in nodes) + lg + "</svg></div>")


def fig_flow():
    """보고서·첫 화면의 도구 흐름. 무엇을 AI가 하고 무엇을 코드가 다시 보는지."""
    cy, bh = 104, 54
    nodes = [
        dict(id="A", x=0, y=cy - bh / 2, w=98, h=bh, kind="io", title="공고번호", sub=["나라장터 API로", "공고 값·첨부 받기"]),
        dict(id="B", x=122, y=cy - bh / 2, w=114, h=bh, kind="code", title="글자 뽑기", sub=["HWP·HWPX·PDF", "표는 행마다 머리글"]),
        dict(id="C", x=304, y=22, w=150, h=bh, kind="ai", title="① 참가자격 9개 항목", sub=["③ 판정과 원문 인용", "AI · Claude Sonnet 5.5"]),
        dict(id="E", x=304, y=cy - 21, w=150, h=42, kind="code", title="③ 규칙 판정", sub=["법령 조문을 옮긴 규칙"]),
        dict(id="D", x=304, y=132, w=150, h=bh, kind="ai", title="② 독소 후보 12유형", sub=["원문 인용과 이유", "AI · gpt-6.1-sol"]),
        dict(id="F", x=484, y=36, w=132, h=136, kind="code", title="④ 다시 검사",
             sub=["인용을 원문과 대조", "LLM·규칙 판정 비교", "판정 모델 확률", "AI · gpt-decision", "재검토 신호 5가지"]),
        dict(id="G", x=644, y=cy - 42, w=106, h=84, kind="io", title="company.json",
             sub=["gate", "OK·PROVISIONAL", "·BLOCKED", "자동 제외 여부"]),
    ]
    edges = [("A", "B"), ("B", "C", "근거 부분"), ("B", "D", "독소 구역"), ("C", "E"),
             ("C", "F"), ("E", "F"), ("D", "F"), ("F", "G")]
    heads = [(49, "받기"), (179, "읽기"), (379, "판정"), (550, "검사"), (697, "결과")]
    return svg_flow(nodes, edges, 750, 214, heads, label="도구 흐름: 받기, 읽기, 판정, 검사, 결과")


def fig_gpu():
    """96GB 안에 무엇이 들어가나. kanana 조각 하나만 칠하고, 넘치는 것은 96GB 선 밖으로 나간 모양으로 보인다."""
    W, L, scale = 750, 128, 5.45          # 1GB = 5.45px. 27B 막대(약 111GB)까지 들어가게
    x96 = L + 96 * scale
    def bar(y, segs, name, note):
        out, x = [f'<text x="0" y="{y + 11}" font-size="12" font-weight="700" fill="#15191e">{name}</text>'
                  f'<text x="0" y="{y + 25}" font-size="10.5" fill="#5f6b77">{note}</text>'], L
        for gb, fill, stroke, txt, tcol in segs:
            w = gb * scale
            out.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="26" rx="4" fill="{fill}" stroke="{stroke}"/>')
            if txt:   # 막대 색 테두리로 96GB 선이 글자를 가로지르지 않게 한다. weasyprint는 paint-order를 무시해 글자를 두 번 그린다
                at = f'x="{x + w / 2:.1f}" y="{y + 17}" font-size="11" text-anchor="middle"'
                texts.append(f'<text {at} fill="{fill}" stroke="{fill}" stroke-width="4" stroke-linejoin="round">{txt}</text>'
                             f'<text {at} fill="{tcol}">{txt}</text>')
            x += w
        return "".join(out)
    texts = []
    rows = [
        bar(18, [(70, "#d9dde2", "#fff", "회사 LLM·다른 기능 70GB [가정]", "#3d4650"), (10, "#eceef1", "#fff", "~80", "#5f6b77"),
                 (9.6, "#1d5fbf", "#fff", "kanana", "#fff"), (6.4, "#fff", "#c9d0d8", "", "")],
            "낮: 판정 모델", "남는 16~26GB에 9.6GB"),
        bar(52, [(70, "#d9dde2", "#fff", "회사 LLM·다른 기능 70GB [가정]", "#3d4650"), (10, "#eceef1", "#fff", "~80", "#5f6b77"),
                 (30.9, "#fff", "#8a94a0", "Qwen3.8-27B 가중치 30.9GB", "#3d4650")],
            "낮: 생성형 27B", "가중치만으로 넘침"),
        bar(86, [(65, "#fff", "#1d5fbf", "판정 모델 전체 학습 60~65GB [추정]", "#1d5fbf")],
            "밤: 학습", "96GB를 통째로 쓸 때"),
    ]
    return (f'<div class="fig"><svg class="flow-svg" viewBox="0 0 {W} 120" role="img" aria-label="96GB GPU 안의 자리" '
            f'font-family="Apple SD Gothic Neo, Malgun Gothic, Noto Sans KR, sans-serif" xmlns="http://www.w3.org/2000/svg">'
            + "".join(rows) +
            f'<line x1="{x96}" y1="10" x2="{x96}" y2="116" stroke="#15191e" stroke-width="1.4" stroke-dasharray="4 3"/>'
            + "".join(texts) +
            f'<text x="{x96 - 4}" y="8" font-size="11" font-weight="700" fill="#15191e" text-anchor="end">96GB</text></svg></div>')


def fig_steps(steps, label, emph=0):
    """왼쪽에서 오른쪽으로 이어지는 단계. steps: (머리, 제목, [설명 줄]). 칠은 emph 하나에만."""
    n, W, gap = len(steps), 750, 34
    w = (W - gap * (n - 1)) / n
    hmax = 26 + 15 * max(len(s[2]) for s in steps) + 14
    nodes = [dict(id=str(i), x=round(i * (w + gap), 1), y=18, w=round(w, 1), h=hmax, kind="code" if i == emph else "io",
                  title=t, sub=sub) for i, (_, t, sub) in enumerate(steps)]
    heads = [(round(i * (w + gap) + w / 2, 1), h) for i, (h, _, _) in enumerate(steps)]
    edges = [(str(i), str(i + 1)) for i in range(n - 1)]
    return svg_flow(nodes, edges, W, hmax + 24, heads, legend=False, label=label)


def figures():
    rows = json.loads((ROOT / "docs/figure_data.json").read_text())["notices"]
    return {"{{fig_gate}}": fig_gate(rows), "{{fig_time}}": fig_time(rows), "{{fig_flow}}": fig_flow(),
            "{{fig_gpu}}": fig_gpu(),
            "{{fig_task2_steps}}": fig_steps([
                ("지금, GPU 없이", "정답 쌓기", ["고객이 고친 항목·확인한 후보 저장", "고친 규격 짝을 매주 수집"]),
                ("1~2주", "kanana 일부 학습", ["약관 확인 뒤 LLM 라벨 1,500건", "학습에 안 쓴 사람 정답 50건으로 비교"]),
                ("오르면", "자체 판정 모델", ["독소 줄도 학습", "Apache-2.0 바탕으로 옮김"])],
                "학습 진행 순서"),
            "{{fig_task3_funnel}}": fig_steps([
                ("2주 안", "무료 결과 30곳", ["알파 12곳과 베타 회사에", "공고 판정을 보냄"]),
                ("2주 안 · 직접 만드는 숫자", "약정 12곳", ["낙찰 전 0원, 낙찰하면 수수료", "약정과 결제를 직접 해 봄"]),
                ("그 뒤 한 달", "낙찰 정산 약 11곳", ["알파 평균 낙찰률로 셈 [추정]", "돈을 낸 곳만 유료로 셈"])],
                "첫 유료 고객 10곳까지", emph=1)}


def fill(md):
    for k, v in figures().items():
        md = md.replace(k, v)
    return md


def index(pages):
    """첫 화면은 분량 제한이 없는 과제 소개(docs/overview.md)다. 끝에 제출 문서 카드를 붙인다."""
    cards = "".join(
        f'<div class="card"><h3><a href="{Path(md).stem}.html">{H.escape(t)}</a></h3>'
        f'<div class="meta">{H.escape(meta)} · 인쇄 {pages[md]}쪽 · <a href="{Path(md).stem}.pdf">PDF</a></div></div>'
        for md, t, meta in DOCS)
    cards += "".join(
        f'<div class="card"><h3><a href="{REPO}/blob/main/docs/{f}">{H.escape(t)}</a></h3><div class="meta">{H.escape(m)}</div></div>'
        for f, t, m in [("eval.md", "평가", "회차 표, 틀린 사례, 숫자를 다시 내는 명령"),
                        ("decisions.md", "갈림길과 버린 안", "고른 안마다 버린 안이 실패하는 모습"),
                        ("toxic-cases.md", "독소조항 실사례 모음", "사례 114건, 기관·업체 이름은 뺌")])
    cards += ('<div class="card"><h3><a href="demo.html">시연 페이지: 직접 써 보기</a></h3>'
              '<div class="meta">샘플 공고번호로 직접 실행하고, 실제 실행 기록과 공고 30건의 결과를 봄</div></div>')
    cards = f'<div class="cards">{cards}</div>'
    md = fill((ROOT / "docs/overview.md").read_text().replace("{{cards}}", cards))
    title = md.splitlines()[0].lstrip("# ").strip()
    body = markdown.markdown(md, extensions=["tables", "md_in_html", "fenced_code"])
    (ROOT / "docs/index.html").write_text(page(title, body, "index"))
    print(ROOT / "docs/index.html")


if __name__ == "__main__":
    if sys.argv[1:]:
        for arg in sys.argv[1:]:
            build(Path(arg))
    else:
        index({md: build(ROOT / "docs" / md) for md, _, _ in DOCS})
