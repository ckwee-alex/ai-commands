#!/usr/bin/env python3
"""Shared markdown-to-HTML renderer.

Renders the markdown subset the workflow's HTML pages use (ATX headings,
unordered and ordered lists, pipe tables, fenced code, thematic breaks, and
inline bold, italic, code and links). `render_digest.py` depends on this
directly. `plan.html` pages are now hand-authored via the `impl-plan-html`
skill rather than generated from this renderer.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

FENCE_RE = re.compile(r"^(?P<indent> *)(?P<ticks>`{3,})(?P<lang>[\w+-]*)\s*$")
HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.*?)\s*$")
HR_RE = re.compile(r"^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")
UL_RE = re.compile(r"^(?P<indent> *)[-*+]\s+(?P<text>.*)$")
OL_RE = re.compile(r"^(?P<indent> *)(?P<num>\d+)[.)]\s+(?P<text>.*)$")
TABLE_DELIM_RE = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")
OVERVIEW_DIRECTIVE_RE = re.compile(
    r"^\s*<!--\s*overview:\s*(?P<mode>default|drawer|timeline|omit)\s*-->\s*$",
    re.IGNORECASE,
)
OVERVIEW_CONTEXT_RE = re.compile(
    r"^\s*<!--\s*overview-context:\s*(?P<text>.*?)\s*-->\s*$",
    re.IGNORECASE,
)

CODE_RE = re.compile(r"`([^`]+)`")
ENTITY_RE = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
BOLD_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S)
ITALIC_RE = re.compile(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])")
LABEL_RE = re.compile(
    r"^\s*(?:>\s*)?(?:\*\*)?"
    r"(?P<label>Status|Verified(?:\s+locally)?|Proposed)"
    r"\s*:\s*(?:\*\*)?\s*(?P<value>.*)$",
    re.IGNORECASE,
)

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
.skip-link {
  position: fixed; left: 1rem; top: 1rem; z-index: 10; transform: translateY(-200%);
  background: var(--slate); color: var(--white); padding: .55rem .8rem; border-radius: 4px;
}
.skip-link:focus { transform: translateY(0); }
a:focus-visible { outline: 3px solid var(--clay); outline-offset: 3px; border-radius: 2px; }
.heading-anchor { color: inherit; text-decoration: none; }
.heading-anchor:hover::after { content: " #"; color: var(--gray-500); font-family: var(--mono); }
.plan-label { padding: .6rem .75rem; background: var(--gray-100); border-left: 3px solid var(--gray-300); }
.plan-label-name { display: inline-block; margin-right: .45rem; font-family: var(--mono);
  font-size: .7rem; font-weight: 600; text-transform: uppercase; letter-spacing: .05em; }
.plan-label-status { border-left-color: var(--clay); }
.plan-label-verified { border-left-color: var(--olive); }
.plan-label-proposed { border-left-color: var(--rust); }
.sev {
  display: inline-block; font-family: var(--mono); font-size: 11px; font-weight: 600;
  padding: 2px 8px; border-radius: 6px; background: var(--gray-100); color: var(--gray-700);
}
.sev-high { background: #F3D9CC; color: #8A3B1E; }
.sev-med { background: var(--oat); color: var(--slate); }
.sev-low { background: #E4E9DC; color: #4B5C39; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { scroll-behavior: auto !important; transition-duration: .01ms !important; }
}
@media print {
  body { padding: 0; background: var(--white); font-size: 11pt; }
  .page { max-width: none; }
  .skip-link { display: none; }
  section, pre, table { break-inside: avoid; }
  a { color: var(--slate); text-decoration: none; }
  a[href^="http"]::after { content: " (" attr(href) ")"; font-size: .8em; overflow-wrap: anywhere; }
}
"""

SEVERITY_PILLS = {
    "CRITICAL": "high",
    "HIGH": "high",
    "MED": "med",
    "MEDIUM": "med",
    "LOW": "low",
}


def safe_href(value: str) -> str | None:
    """Return a link target unless it uses a browser-executable URL scheme."""
    scheme = urlsplit(html.unescape(value)).scheme.casefold()
    if scheme and scheme not in {"http", "https", "mailto", "file"}:
        return None
    return value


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
    def render_link(match: re.Match[str]) -> str:
        href = safe_href(match.group(2))
        label = html.escape(match.group(1))
        if href is None:
            return stash(label)
        return stash(f'<a href="{html.escape(href, quote=True)}">{label}</a>')

    text = LINK_RE.sub(render_link, text)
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


def render_label(line: str) -> str | None:
    """Render an explicit Status / Verified / Proposed line, or None if absent."""
    match = LABEL_RE.match(line)
    if not match:
        return None
    label_text = re.sub(r"\s+", " ", match.group("label")).strip()
    kind = label_text.split()[0].casefold()
    value = match.group("value")
    suffix = f" {render_inline(value)}" if value else ""
    return (
        f'<p class="plan-label plan-label-{kind}" data-label="{kind}">'
        f'<span class="plan-label-name">{html.escape(label_text)}</span>{suffix}</p>'
    )


def plain_heading(text: str) -> str:
    """Remove inline markdown notation for labels, anchors, and classification."""
    text = CODE_RE.sub(r"\1", text)
    text = LINK_RE.sub(r"\1", text)
    text = html.unescape(text)
    return re.sub(r"[*~]", "", text).strip()


def normalized_heading_words(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKD", plain_heading(text)).casefold()
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return tuple(re.findall(r"[a-z0-9]+", ascii_text))


def classify_heading(text: str) -> tuple[str, ...]:
    """Map only explicit, whole heading words and phrases to review categories."""
    words = normalized_heading_words(text)
    word_set = set(words)

    def phrase(*parts: str) -> bool:
        width = len(parts)
        return any(words[i : i + width] == parts for i in range(len(words) - width + 1))

    categories: list[str] = []
    if "summary" in word_set or "tldr" in word_set or phrase("tl", "dr"):
        categories.append("summary")
    if word_set.intersection({"decision", "decisions", "design", "recommendation", "recommendations"}):
        categories.append("decision")
    if (
        word_set.intersection({"milestone", "milestones", "implementation"})
        or phrase("execution", "sequence")
    ):
        categories.append("implementation")
    if word_set.intersection({"risk", "risks"}):
        categories.append("risks")
    if phrase("open", "question") or phrase("open", "questions"):
        categories.append("open-questions")
    if word_set.intersection({"verification", "testing"}):
        categories.append("verification")
    if "rollback" in word_set:
        categories.append("rollback")
    if (
        phrase("key", "file")
        or phrase("key", "files")
        or phrase("affected", "file")
        or phrase("affected", "files")
    ):
        categories.append("files")
    return tuple(categories)


def heading_slug(text: str) -> str:
    words = normalized_heading_words(text)
    return "-".join(words) or "section"


@dataclass(frozen=True)
class Heading:
    source_level: int
    render_level: int
    text: str
    raw: str
    anchor: str
    categories: tuple[str, ...]


def heading_html(heading: Heading) -> str:
    anchor = html.escape(heading.anchor, quote=True)
    category_attr = (
        f' data-category="{html.escape(" ".join(heading.categories), quote=True)}"'
        if heading.categories
        else ""
    )
    return (
        f'<h{heading.render_level} id="{anchor}"{category_attr}>'
        f'<a class="heading-anchor" href="#{anchor}">{render_inline(heading.raw)}</a>'
        f"</h{heading.render_level}>"
    )


def render_cell(cell: str) -> str:
    """Render a table cell, promoting a bare severity word to a pill."""
    bare = re.sub(r"[*`]", "", cell).strip()
    modifier = SEVERITY_PILLS.get(bare.upper())
    if modifier:
        return f'<span class="sev sev-{modifier}">{html.escape(bare)}</span>'
    return render_inline(cell)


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
        self.source_title = ""
        self.section_open = False
        self.headings_by_line, self.headings = self.scan_headings()

    def scan_headings(self) -> tuple[dict[int, Heading], list[Heading]]:
        headings_by_line: dict[int, Heading] = {}
        headings: list[Heading] = []
        anchors: dict[str, int] = {}
        title_seen = False
        fence_ticks = 0
        for index, line in enumerate(self.lines):
            fence = FENCE_RE.match(line)
            if fence:
                ticks = len(fence.group("ticks"))
                if not fence_ticks:
                    fence_ticks = ticks
                elif ticks >= fence_ticks and not fence.group("lang"):
                    fence_ticks = 0
                continue
            if fence_ticks:
                continue
            match = HEADING_RE.match(line)
            if not match:
                continue
            source_level = len(match.group("hashes"))
            if source_level == 1 and not title_seen:
                title_seen = True
                self.source_title = match.group("text")
                continue
            base = heading_slug(match.group("text"))
            anchors[base] = anchors.get(base, 0) + 1
            anchor = base if anchors[base] == 1 else f"{base}-{anchors[base]}"
            heading = Heading(
                source_level=source_level,
                render_level=2 if source_level <= 2 else source_level,
                text=plain_heading(match.group("text")),
                raw=match.group("text"),
                anchor=anchor,
                categories=classify_heading(match.group("text")),
            )
            headings_by_line[index] = heading
            headings.append(heading)
        return headings_by_line, headings

    def render(self) -> str:
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if not line.strip():
                self.i += 1
            elif OVERVIEW_DIRECTIVE_RE.match(line) or OVERVIEW_CONTEXT_RE.match(line):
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
        heading = self.headings_by_line.get(self.i)
        self.i += 1
        if level == 1 and not self.title:
            self.title = match.group("text")
            return
        assert heading
        rendered_heading = heading_html(heading)
        if level <= 2:
            self.close_section()
            self.out.append(f'<section aria-labelledby="{html.escape(heading.anchor, quote=True)}">')
            self.section_open = True
            self.out.append(rendered_heading)
            return
        self.out.append(rendered_heading)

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
            "<tr>" + "".join(f"<td>{render_cell(cell)}</td>" for cell in row) + "</tr>"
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
            if (
                not line.strip()
                or HEADING_RE.match(line)
                or HR_RE.match(line)
                or FENCE_RE.match(line)
                or OVERVIEW_DIRECTIVE_RE.match(line)
                or OVERVIEW_CONTEXT_RE.match(line)
            ):
                break
            if UL_RE.match(line) or OL_RE.match(line) or self.at_table():
                break
            body.append(line.strip())
            self.i += 1
        while body:
            label = render_label(body[0])
            if label is None:
                break
            self.out.append(label)
            body.pop(0)
        if body:
            self.out.append(f"<p>{render_inline(' '.join(body))}</p>")
