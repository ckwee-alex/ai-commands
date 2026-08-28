#!/usr/bin/env python3
"""Render an approved plan's markdown into a self-contained review page.

`plan.md` is the single authored artifact. `plan.html` is generated from it and
is safe to delete and regenerate, so the two can never drift.

Supports the markdown subset the plans actually use: ATX headings, unordered and
ordered lists, pipe tables, fenced code, thematic breaks, and inline bold,
italic, code and links. Anything else passes through as escaped text.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

FENCE_RE = re.compile(r"^(?P<indent> *)(?P<ticks>`{3,})(?P<lang>[\w+-]*)\s*$")
HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.*?)\s*$")
HR_RE = re.compile(r"^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")
UL_RE = re.compile(r"^(?P<indent> *)[-*+]\s+(?P<text>.*)$")
OL_RE = re.compile(r"^(?P<indent> *)(?P<num>\d+)[.)]\s+(?P<text>.*)$")
TABLE_DELIM_RE = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")

CODE_RE = re.compile(r"`([^`]+)`")
ENTITY_RE = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
BOLD_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S)
ITALIC_RE = re.compile(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])")

PLAN_CSS = """
/* Generated-plan additions: constructs report-style.css does not cover. */
main { max-width: 62rem; margin: 0 auto; }
section { margin-bottom: 2rem; }
h3 { font-family: var(--sans); font-size: 1rem; margin: 1.4rem 0 .5rem; color: var(--gray-700); }
h4 { font-family: var(--sans); font-size: .92rem; margin: 1.1rem 0 .4rem; color: var(--gray-500); }
p { margin: .6rem 0; }
ul, ol { margin: .6rem 0 .6rem 1.3rem; padding-left: .4rem; }
li { margin: .3rem 0; }
li > ul, li > ol { margin: .25rem 0 .25rem 1rem; }
table { border-collapse: collapse; width: 100%; margin: .9rem 0; font-size: .9rem; }
th, td { border: 1px solid var(--gray-300); padding: .45rem .6rem; text-align: left; vertical-align: top; }
th { background: var(--gray-100); font-family: var(--sans); font-weight: 600; }
tr:nth-child(even) td { background: color-mix(in srgb, var(--gray-100) 45%, transparent); }
pre { background: var(--gray-100); border: var(--border); border-radius: var(--radius-panel);
      padding: .8rem 1rem; overflow-x: auto; margin: .8rem 0; }
pre code { background: none; padding: 0; font-size: .85rem; line-height: 1.5; }
a { color: var(--rust); }
"""


def render_inline(text: str) -> str:
    """Escape a span of text, then re-introduce the inline markup it declared."""
    placeholders: list[str] = []

    def stash(rendered: str) -> str:
        placeholders.append(rendered)
        return f"\x00{len(placeholders) - 1}\x00"

    text = CODE_RE.sub(lambda m: stash(f"<code>{html.escape(m.group(1))}</code>"), text)
    # A valid entity reference in the source is already an entity; re-escaping it
    # would surface the raw "&amp;" to the reader.
    text = ENTITY_RE.sub(lambda m: stash(m.group(0)), text)
    text = LINK_RE.sub(
        lambda m: stash(
            f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1))}</a>'
        ),
        text,
    )
    text = html.escape(text)
    text = BOLD_RE.sub(r"<strong>\1</strong>", text)
    text = ITALIC_RE.sub(r"<em>\1</em>", text)

    # A stashed span can nest inside a later one — `[`Name.java`](url)` stashes the
    # code span, then the link that contains it. re.sub never rescans what it just
    # inserted, so restore until the text stops changing.
    slot = re.compile(r"\x00(\d+)\x00")
    for _ in range(len(placeholders) + 1):
        restored = slot.sub(lambda m: placeholders[int(m.group(1))], text)
        if restored == text:
            break
        text = restored
    return text


def split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


class Renderer:
    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self.i = 0
        self.out: list[str] = []
        self.title = ""
        self.section_open = False

    def render(self) -> str:
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if not line.strip():
                self.i += 1
            elif FENCE_RE.match(line):
                self.code_block()
            elif HEADING_RE.match(line):
                self.heading()
            elif HR_RE.match(line):
                self.out.append('<hr class="rule">')
                self.i += 1
            elif self.at_table():
                self.table()
            elif UL_RE.match(line) or OL_RE.match(line):
                self.list_block()
            else:
                self.paragraph()
        self.close_section()
        return "\n".join(self.out)

    def close_section(self) -> None:
        if self.section_open:
            self.out.append("</section>")
            self.section_open = False

    def heading(self) -> None:
        match = HEADING_RE.match(self.lines[self.i])
        assert match
        level = len(match.group("hashes"))
        text = render_inline(match.group("text"))
        self.i += 1
        if level == 1 and not self.title:
            self.title = match.group("text")
            return
        if level <= 2:
            self.close_section()
            self.out.append("<section>")
            self.section_open = True
            self.out.append(f"<h2>{text}</h2>")
            return
        self.out.append(f"<h{level}>{text}</h{level}>")

    def code_block(self) -> None:
        opening = FENCE_RE.match(self.lines[self.i])
        assert opening
        ticks = opening.group("ticks")
        lang = opening.group("lang")
        self.i += 1
        body: list[str] = []
        while self.i < len(self.lines):
            closing = FENCE_RE.match(self.lines[self.i])
            if closing and len(closing.group("ticks")) >= len(ticks) and not closing.group("lang"):
                self.i += 1
                break
            body.append(self.lines[self.i])
            self.i += 1
        attr = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
        self.out.append(f"<pre><code{attr}>{html.escape(chr(10).join(body))}</code></pre>")

    def at_table(self) -> bool:
        line = self.lines[self.i]
        following = self.lines[self.i + 1] if self.i + 1 < len(self.lines) else ""
        return "|" in line and TABLE_DELIM_RE.match(following) is not None

    def table(self) -> None:
        headers = split_row(self.lines[self.i])
        self.i += 2
        rows: list[list[str]] = []
        while self.i < len(self.lines) and "|" in self.lines[self.i] and self.lines[self.i].strip():
            rows.append(split_row(self.lines[self.i]))
            self.i += 1
        head = "".join(f"<th>{render_inline(cell)}</th>" for cell in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{render_inline(cell)}</td>" for cell in row) + "</tr>"
            for row in rows
        )
        self.out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")

    def list_block(self, depth: int = 0) -> None:
        ordered = OL_RE.match(self.lines[self.i]) is not None
        tag = "ol" if ordered else "ul"
        self.out.append(f"<{tag}>")
        while self.i < len(self.lines):
            line = self.lines[self.i]
            match = OL_RE.match(line) or UL_RE.match(line)
            if not match:
                if not line.strip() and self.next_line_continues_list():
                    self.i += 1
                    continue
                break
            indent = len(match.group("indent"))
            if indent < depth:
                break
            if indent > depth:
                self.list_block(indent)
                self.out.append("</li>")
                continue
            if (OL_RE.match(line) is not None) != ordered:
                break
            self.out.append(f"<li>{render_inline(match.group('text'))}")
            self.i += 1
            if self.i < len(self.lines):
                nxt = OL_RE.match(self.lines[self.i]) or UL_RE.match(self.lines[self.i])
                if nxt and len(nxt.group("indent")) > indent:
                    continue
            self.out.append("</li>")
        self.out.append(f"</{tag}>")

    def next_line_continues_list(self) -> bool:
        j = self.i + 1
        while j < len(self.lines) and not self.lines[j].strip():
            j += 1
        return j < len(self.lines) and bool(UL_RE.match(self.lines[j]) or OL_RE.match(self.lines[j]))

    def paragraph(self) -> None:
        body: list[str] = []
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if not line.strip() or HEADING_RE.match(line) or HR_RE.match(line) or FENCE_RE.match(line):
                break
            if UL_RE.match(line) or OL_RE.match(line) or self.at_table():
                break
            body.append(line.strip())
            self.i += 1
        if body:
            self.out.append(f"<p>{render_inline(' '.join(body))}</p>")


def render(markdown: str, *, css: str = "", title: str | None = None) -> str:
    renderer = Renderer(markdown.replace("\r\n", "\n").split("\n"))
    body = renderer.render()
    page_title = title or renderer.title or "Implementation plan"
    styles = "\n".join(part for part in (css.strip(), PLAN_CSS.strip()) if part)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(page_title)}</title>
<style>
{styles}
</style>
</head>
<body>
<div class="page">
<header><div class="header-top"><h1>{html.escape(page_title)}</h1></div></header>
<main>
{body}
</main>
<footer>Generated from plan.md — edit the markdown and re-render.</footer>
</div>
</body>
</html>
"""


def default_css_path() -> Path:
    return Path(__file__).resolve().parent / "report-style.css"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render plan.md into a self-contained plan.html")
    parser.add_argument("--plan", required=True, help="Path to plan.md")
    parser.add_argument("--out", help="Output path (default: plan.html beside the plan)")
    parser.add_argument("--css", help="Stylesheet to inline (default: workflow/report-style.css)")
    args = parser.parse_args(argv)

    plan = Path(args.plan).expanduser()
    if not plan.is_file():
        print(f"plan not found: {plan}", file=sys.stderr)
        return 1
    css_path = Path(args.css).expanduser() if args.css else default_css_path()
    css = css_path.read_text(encoding="utf-8") if css_path.is_file() else ""
    out = Path(args.out).expanduser() if args.out else plan.with_suffix(".html")
    out.write_text(render(plan.read_text(encoding="utf-8"), css=css), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
