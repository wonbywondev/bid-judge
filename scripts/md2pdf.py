"""docs/*.md를 A4 PDF로 만든다(보고서 분량 확인과 제출용).
  DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run --no-project --with weasyprint --with markdown python -I scripts/md2pdf.py docs/report.md"""
import sys
from pathlib import Path

import markdown
import weasyprint

CSS = """
@page { size: A4; margin: 16mm 16mm 15mm 16mm; @bottom-center { content: counter(page) " / " counter(pages); font-size: 8pt; color: #888; } }
body { font-family: 'Apple SD Gothic Neo', sans-serif; font-size: 9.4pt; line-height: 1.5; color: #111; }
h1 { font-size: 15pt; margin: 0 0 4pt; }
h2 { font-size: 11.5pt; margin: 11pt 0 3pt; border-bottom: 1px solid #ccc; padding-bottom: 1pt; }
p { margin: 3pt 0; }
ul { margin: 2pt 0; padding-left: 14pt; }
li { margin: 1.5pt 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0; font-size: 8.6pt; }
th, td { border: 1px solid #bbb; padding: 2pt 4pt; vertical-align: top; }
th { background: #f2f2f2; }
code { font-family: Menlo, monospace; font-size: 8.4pt; }
"""

for arg in sys.argv[1:]:
    src = Path(arg)
    html = markdown.markdown(src.read_text(), extensions=["tables"])
    out = src.with_suffix(".pdf")
    doc = weasyprint.HTML(string=f"<html><body>{html}</body></html>").render(stylesheets=[weasyprint.CSS(string=CSS)])
    doc.write_pdf(out)
    print(out, len(doc.pages), "pages")
