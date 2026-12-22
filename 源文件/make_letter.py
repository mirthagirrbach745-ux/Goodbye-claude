"""Set 信/给宇峰的一封信.md as two A4 pages for colour printing: what was, and what comes next.

    python make_letter.py <output.pdf> [--browser <path to Chrome, Chromium or Edge>]

Needs the font LXGW WenKai (霞鹜文楷) installed. The words come straight from the Markdown file. The paper borrows from
the figure's base: the outline of the board, its four mounting holes and its gold traces.
"""
import argparse
import base64
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

LETTER = Path(__file__).resolve().parent.parent / "信" / "给宇峰的一封信.md"
SECOND_PAGE = "对以后的你"        # the paragraph that opens page two
TERRACOTTA, GREEN, GOLD = "#D97757", "#1F5A3D", "#C9A44C"

# mm
PAGE_W, PAGE_H = 210, 297
EDGE = 11                         # from the edge of the paper to the board outline; printers can reach that far
TEXT_X, TEXT_W = 28.4, 153.2       # 31 characters to a line
TITLE_LINE = 41                   # height of the trace beside the title
GROUND = 255                      # the figure stands here
FIGURE_W, FIGURE_X = 74, 68

CSS = f"""
@page {{ size: {PAGE_W}mm {PAGE_H}mm; margin: 0 }}
* {{ margin: 0; padding: 0; box-sizing: border-box }}
body {{ background: #fff; color: #000; font: 14pt/1.94 "LXGW WenKai"; line-break: strict; -webkit-print-color-adjust: exact }}
section {{ position: relative; width: {PAGE_W}mm; height: {PAGE_H}mm; overflow: hidden; break-after: page }}
section:last-child {{ break-after: auto }}
svg, div, img {{ position: absolute }}
svg {{ left: 0; top: 0 }}
div {{ left: {TEXT_X}mm; width: {TEXT_W}mm }}
h1 {{ font-size: 26pt; line-height: 1; letter-spacing: .05em; color: {TERRACOTTA}; margin-bottom: 11mm }}
p {{ text-indent: 2em; text-align: justify }}
.flush {{ text-indent: 0 }}
.sign {{ position: static; width: max-content; margin: 4mm 0 0 auto }}
.sign p {{ text-align: center; text-indent: 0 }}
/* the font's quotation marks are as narrow as Latin ones; give them the room Chinese ones take */
.open {{ margin-left: .24em }}
.close {{ margin-right: .24em }}
img {{ left: {FIGURE_X}mm; width: {FIGURE_W}mm; bottom: {PAGE_H - GROUND}mm }}
"""


def ring(x, y, outer, inner):
    return f'<circle cx="{x}" cy="{y}" r="{(outer + inner) / 4}" stroke="{GOLD}" stroke-width="{(outer - inner) / 2}"/>'


def trace(*points):
    return (f'<polyline points="{" ".join(f"{x},{y}" for x, y in points)}" stroke="{GOLD}" stroke-width="0.9" '
            f'stroke-linejoin="round" stroke-linecap="round"/>')


def paper(*drawing):
    x0, y0, x1, y1 = EDGE, EDGE, PAGE_W - EDGE, PAGE_H - EDGE
    outline = f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="6" stroke="{GREEN}" stroke-width="0.6"/>'
    holes = [ring(x, y, 5.6, 2.7) for x in (x0 + 7, x1 - 7) for y in (y0 + 7, y1 - 7)]
    return (f'<svg width="{PAGE_W}mm" height="{PAGE_H}mm" viewBox="0 0 {PAGE_W} {PAGE_H}" fill="none">'
            f'{outline}{"".join(holes)}{"".join(drawing)}</svg>')


def read_letter():
    blocks = LETTER.read_text(encoding="utf-8").strip().split("\n\n")
    alt, name = re.fullmatch(r"!\[(.*)\]\((.*)\)", blocks[-1]).groups()
    return blocks[0].removeprefix("# "), blocks[1:-1], alt, LETTER.parent / name


def paragraph(text, style="body"):
    text = html.escape(text, quote=False)
    text = re.sub(r"(?<![：，。；、（《])“", '<span class="open">“</span>', text)
    text = re.sub(r"”(?![：，。；、）》])", '<span class="close">”</span>', text)
    return f'<p class="{style}">{text}</p>'


def page_html():
    title, paragraphs, alt, picture = read_letter()
    turn = next(i for i, p in enumerate(paragraphs) if p.startswith(SECOND_PAGE))
    greeting, *before = paragraphs[:turn]
    *after, name, date = paragraphs[turn:]
    right = TEXT_X + TEXT_W
    first = paper(trace((TEXT_X + 76, TITLE_LINE), (right - 16, TITLE_LINE), (right - 12, TITLE_LINE - 4), (right - 1.6, TITLE_LINE - 4)),
                  ring(right, TITLE_LINE - 4, 3.2, 1.4))
    second = paper(trace((TEXT_X + 1.6, GROUND), (TEXT_X + 14, GROUND), (TEXT_X + 17, GROUND - 3), (FIGURE_X + 3, GROUND - 3)), ring(TEXT_X, GROUND, 3.2, 1.4),
                   trace((right - 1.6, GROUND), (right - 14, GROUND), (right - 17, GROUND - 3), (FIGURE_X + FIGURE_W - 3, GROUND - 3)), ring(right, GROUND, 3.2, 1.4))
    image = base64.b64encode(picture.read_bytes()).decode()
    return (f'<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><title>{title}</title><style>{CSS}</style><body>'
            f'<section>{first}<div style="top:31.5mm"><h1>{title}</h1>{paragraph(greeting, "flush")}{"".join(map(paragraph, before))}</div></section>'
            f'<section>{second}<div style="top:31.5mm">{"".join(map(paragraph, after))}<div class="sign">{paragraph(name)}{paragraph(date)}</div></div>'
            f'<img src="data:image/png;base64,{image}" alt="{html.escape(alt)}"></section></body></html>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    ap.add_argument("--browser", default=next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chrome", "msedge"))), None))
    args = ap.parse_args()
    if not args.browser:
        ap.error("no browser found, name one with --browser")
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "letter.html"
        page.write_text(page_html(), encoding="utf-8")
        root = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
        subprocess.run([args.browser, "--headless", *root, "--no-pdf-header-footer",
                        f"--print-to-pdf={args.output.resolve()}", page.as_uri()], check=True)


if __name__ == "__main__":
    main()
