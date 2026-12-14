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
        ("task3-sales.md", "첫 유료 고객 10곳", "과제 3 · A4 1장")]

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


def page(title, body, current):
    return (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{H.escape(title)}</title>'
            f"<style>{CSS}</style></head><body>{nav(current)}<main>{body}</main>"
            f'<div class="foot">원성일 · 일렉테리어 AI 프로블럼 솔버 과제 · 2026-12-14</div></body></html>')


def build(src):
    md = src.read_text()
    title = md.splitlines()[0].lstrip("# ").strip()
    doc = page(title, markdown.markdown(md, extensions=["tables"]), src.stem)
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
    cards = f'<div class="cards">{cards}</div>'
    rows = json.loads((ROOT / "docs/figure_data.json").read_text())["notices"]
    md = ((ROOT / "docs/overview.md").read_text().replace("{{cards}}", cards)
          .replace("{{fig_gate}}", fig_gate(rows)).replace("{{fig_time}}", fig_time(rows)))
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
