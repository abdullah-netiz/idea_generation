"""Assemble docs/report/report.md from its section files and print docs/report/report.pdf.

    pip install markdown==3.7
    npm install --prefix /tmp/mermaid mermaid@11        # once, for the architecture figure
    python scripts/build_report.py \\
        --mermaid-js /tmp/mermaid/node_modules/mermaid/dist/mermaid.min.js

The section files in docs/report/ are the source; report.md is generated (do not edit it).
The PDF is printed by headless Chrome/Chromium (CHROME env var or the first one on PATH).
Mermaid blocks are rendered in the browser before printing, so the figure is a diagram and not
its source text. Without --mermaid-js the build stops, unless --allow-raw-mermaid is given.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "report"
PARTS = [
    "header",
    "summary",
    "architecture",
    "verdict",
    "kb",
    "finetune",
    "agentops",
    "platform",
    "ui",
    "limits",
    "contribution",
    "appendix",
]
SEP = "\n\n\n---\n\n\n"

CSS = """
@page { size: A4; margin: 10mm 10mm; }
body { font-family: "DejaVu Sans", Arial, sans-serif; font-size: 8.4pt; line-height: 1.28;
       color: #111; }
h1 { font-size: 13pt; margin: 10pt 0 4pt; border-bottom: 1px solid #999; }
h2 { font-size: 10.5pt; margin: 8pt 0 3pt; }
h3 { font-size: 9.5pt; margin: 6pt 0 2pt; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0; font-size: 7.4pt;
        page-break-inside: auto; }
th, td { border: 1px solid #bbb; padding: 1.5pt 3pt; vertical-align: top; }
th { background: #eee; }
tr { page-break-inside: avoid; }
code { font-family: "DejaVu Sans Mono", monospace; font-size: 7.2pt; background: #f3f3f3;
       padding: 0 1.5pt; }
pre { background: #f6f6f6; padding: 5pt; font-size: 8pt; white-space: pre-wrap; }
pre.mermaid { background: none; text-align: center; }
pre.mermaid svg { max-height: 150mm; max-width: 100%; }
blockquote { color: #444; border-left: 3px solid #ccc; margin: 4pt 0; padding-left: 8pt; }
hr { border: 0; border-top: 1px solid #ddd; margin: 6pt 0; }
ul, ol { margin: 3pt 0; padding-left: 16pt; }
p { margin: 3pt 0; }
img { max-width: 100%; max-height: 120mm; display: block; margin: 4pt auto;
      border: 1px solid #ccc; }
.page-break { page-break-after: always; }
"""


def assemble() -> str:
    chunks = []
    for name in PARTS:
        p = REPORT / f"{name}.md"
        if not p.is_file():
            raise SystemExit(f"missing section file {p}")
        chunks.append(p.read_text(encoding="utf-8").strip())
    # the appendix starts on a new page
    body = (
        chunks[0]
        + "\n\n\n"
        + SEP.join(chunks[1:-1])
        + '\n\n\n<div class="page-break"></div>\n\n\n'
        + chunks[-1]
    )
    return body + "\n"


def to_html(md_text: str, mermaid_js: str | None) -> str:
    import markdown  # type: ignore[import-untyped]

    blocks: list[str] = []

    def keep_mermaid(m: re.Match[str]) -> str:
        blocks.append(m.group(1))
        return f"\n\nMERMAIDBLOCK{len(blocks) - 1}\n\n"

    text = re.sub(r"```mermaid\n(.*?)```", keep_mermaid, md_text, flags=re.S)
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "md_in_html"])
    for i, src in enumerate(blocks):
        body = body.replace(
            f"<p>MERMAIDBLOCK{i}</p>", f'<pre class="mermaid">{html.escape(src)}</pre>'
        )
    script = ""
    if mermaid_js:
        js = Path(mermaid_js).read_text(encoding="utf-8")
        script = (
            f"<script>{js}</script>"
            "<script>mermaid.initialize({startOnLoad: true, theme: 'neutral', "
            "flowchart: {useMaxWidth: true}});</script>"
        )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>Idea Generator with Go / No-Go — Report</title><style>{CSS}</style>"
        f"</head><body>{body}{script}</body></html>"
    )


def find_chrome() -> str:
    env = os.environ.get("CHROME")
    if env:
        return env
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        path = shutil.which(name)
        if path:
            return path
    raise SystemExit("no Chrome/Chromium found; set CHROME=/path/to/chrome")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--mermaid-js", default=os.environ.get("MERMAID_JS"))
    ap.add_argument("--allow-raw-mermaid", action="store_true")
    ap.add_argument("--md-only", action="store_true", help="only write report.md")
    args = ap.parse_args()

    md_text = assemble()
    (REPORT / "report.md").write_text(md_text, encoding="utf-8")
    print("wrote", REPORT / "report.md")
    if args.md_only:
        return 0
    if "```mermaid" in md_text and not args.mermaid_js and not args.allow_raw_mermaid:
        print("ERROR: the report has a mermaid figure; pass --mermaid-js", file=sys.stderr)
        return 2

    page = to_html(md_text, args.mermaid_js)
    # the HTML sits next to the screenshots so relative image paths resolve
    with tempfile.NamedTemporaryFile(
        "w", suffix=".html", dir=REPORT, delete=False, encoding="utf-8"
    ) as f:
        f.write(page)
        html_path = Path(f.name)
    try:
        out = REPORT / "report.pdf"
        subprocess.run(
            [
                find_chrome(),
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--no-pdf-header-footer",
                "--virtual-time-budget=20000",
                f"--print-to-pdf={out}",
                html_path.as_uri(),
            ],
            check=True,
            capture_output=True,
        )
        print("wrote", out)
    finally:
        html_path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
