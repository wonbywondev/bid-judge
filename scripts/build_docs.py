"""제출 문서(docs/*.md)를 HTML과 A4 PDF로 만든다. PDF는 같은 HTML을 인쇄 모양으로 찍은 것이라, PDF 쪽수가 곧 제출 분량이다.
인자가 없으면 제출 문서 셋과 첫 화면(docs/index.html)을 만든다.
  DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run --no-project --with weasyprint --with markdown python -I scripts/build_docs.py [docs/x.md ...]"""
import html as H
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
    md = (ROOT / "docs/overview.md").read_text().replace("{{cards}}", cards)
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
