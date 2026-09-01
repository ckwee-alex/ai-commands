#!/usr/bin/env python3
"""Render a Confluence digest's Markdown into a task-shaped review page."""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

try:
    from .markdown_render import PLAN_CSS, Renderer
except ImportError:  # Script execution from workflow/.
    from markdown_render import PLAN_CSS, Renderer

DIGEST_CSS = """
/* Digest additions: optimize for action scanning and source inspection. */
main { max-width: 58rem; margin: 0 auto; }
.digest-summary { margin-bottom: 1.5rem; }
.digest-summary .stat-num { font-size: 2rem; }
.digest-nav { margin: 0 0 2rem; padding: .8rem 0; border-block: 1px solid var(--gray-300); }
.digest-nav ul { display: flex; flex-wrap: wrap; gap: .4rem 1rem; margin: 0; padding: 0; list-style: none; }
.digest-nav a { font-size: .85rem; }
section { margin-bottom: 2.5rem; }
section[aria-labelledby="act-now"] {
  padding: 1rem 1.2rem;
  background: var(--white);
  border: var(--border);
  border-left: 4px solid var(--rust);
  border-radius: var(--radius-panel);
}
section > ul { margin: .7rem 0; padding: 0; list-style: none; }
section > ul > li {
  position: relative; margin: 0; padding: .8rem 0 .8rem 1.25rem;
  border-top: 1px solid var(--gray-300); color: var(--gray-700);
}
section > ul > li:first-child { border-top: 0; }
section > ul > li::before {
  content: ""; position: absolute; left: .15rem; top: 1.35rem;
  width: .42rem; height: .42rem; border-radius: 2px; background: var(--clay);
}
section[aria-labelledby="act-now"] > ul > li::before { background: var(--rust); }
.source-contract {
  margin: 0 0 1.5rem; color: var(--gray-500); font-family: var(--mono); font-size: .75rem;
}
@media print {
  .digest-nav { display: none; }
  section[aria-labelledby="act-now"] { border-left-color: var(--slate); }
}
"""


def normalize_digest_markdown(markdown: str) -> str:
    """Upgrade legacy all-H3 digest sections without changing nested headings."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    has_h2 = any(re.match(r"^##\s+", line) for line in lines)
    if not has_h2:
        lines = [re.sub(r"^###\s+", "## ", line) for line in lines]
    return "\n".join(lines)


def digest_metrics(markdown: str, renderer: Renderer) -> tuple[int, int, int]:
    top_level_items = sum(1 for line in markdown.splitlines() if re.match(r"^[-*+]\s+", line))
    sources = len(
        re.findall(r"\[[^\]]+\]\(https?://[^)\s]+(?:\s+\"[^\"]*\")?\)", markdown)
    )
    sections = sum(1 for heading in renderer.headings if heading.render_level == 2)
    return top_level_items, sources, sections


def navigation(renderer: Renderer) -> str:
    primary = [heading for heading in renderer.headings if heading.render_level == 2]
    if not primary:
        return ""
    links = "".join(
        f'<li><a href="#{html.escape(heading.anchor, quote=True)}">'
        f"{html.escape(heading.text)}</a></li>"
        for heading in primary
    )
    return f'<nav class="digest-nav" aria-label="Digest sections"><ul>{links}</ul></nav>'


def render_digest(markdown: str, *, css: str = "", title: str | None = None) -> str:
    normalized = normalize_digest_markdown(markdown)
    renderer = Renderer(normalized.split("\n"))
    body = renderer.render()
    page_title = title or renderer.title or "Confluence Reader's Digest"
    items, sources, sections = digest_metrics(normalized, renderer)
    styles = "\n".join(part for part in (css.strip(), PLAN_CSS.strip(), DIGEST_CSS.strip()) if part)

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
<a class="skip-link" href="#digest-content">Skip to digest content</a>
<div class="page">
<header>
  <div class="header-top">
    <h1 id="top">{html.escape(page_title)}</h1>
    <span class="auto-pill">generated review</span>
  </div>
</header>
<div class="summary-band digest-summary" aria-label="Digest overview">
  <div class="stat-card"><div class="stat-num">{items}</div><div class="stat-label">Updates</div></div>
  <div class="stat-card"><div class="stat-num">{sources}</div><div class="stat-label">Source links</div></div>
  <div class="stat-card"><div class="stat-num">{sections}</div><div class="stat-label">Sections</div></div>
  <div class="stat-card warn"><div class="stat-num">1</div><div class="stat-label">Canonical source</div><div class="stat-delta">Markdown</div></div>
</div>
<p class="source-contract">Source-faithful projection · edit the Markdown, then regenerate this page.</p>
{navigation(renderer)}
<main id="digest-content" tabindex="-1">
{body}
</main>
<footer>Generated from digest Markdown — edit the Markdown and re-render.</footer>
</div>
</body>
</html>
"""


def default_css_path() -> Path:
    return Path(__file__).resolve().parent / "report-style.css"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render digest Markdown into self-contained HTML")
    parser.add_argument("--digest", required=True, help="Path to the digest Markdown")
    parser.add_argument("--out", help="Output path (default: .html beside the digest)")
    parser.add_argument("--css", help="Stylesheet to inline (default: workflow/report-style.css)")
    args = parser.parse_args(argv)

    digest = Path(args.digest).expanduser()
    if not digest.is_file():
        print(f"digest not found: {digest}", file=sys.stderr)
        return 1
    css_path = Path(args.css).expanduser() if args.css else default_css_path()
    css = css_path.read_text(encoding="utf-8") if css_path.is_file() else ""
    out = Path(args.out).expanduser() if args.out else digest.with_suffix(".html")
    out.write_text(render_digest(digest.read_text(encoding="utf-8"), css=css), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
