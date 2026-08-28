#!/usr/bin/env python3
"""Behavioural tests for the markdown subset the plan renderer supports."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from render_plan import main, render, render_inline


class InlineTests(unittest.TestCase):
    def test_escapes_text(self) -> None:
        self.assertIn("&lt;script&gt;", render_inline("<script>"))

    def test_code_contents_are_escaped_and_not_reformatted(self) -> None:
        out = render_inline("call `List<String>` and `**not bold**`")
        self.assertIn("<code>List&lt;String&gt;</code>", out)
        self.assertIn("<code>**not bold**</code>", out)
        self.assertNotIn("<strong>", out)

    def test_bold_italic_and_links(self) -> None:
        out = render_inline("**bold** *thin* [docs](https://example.com/a_b)")
        self.assertIn("<strong>bold</strong>", out)
        self.assertIn("<em>thin</em>", out)
        self.assertIn('<a href="https://example.com/a_b">docs</a>', out)

    def test_underscores_and_lone_asterisks_survive(self) -> None:
        out = render_inline("file_name_here and 2 * 3")
        self.assertIn("file_name_here", out)
        self.assertNotIn("<em>", out)

    def test_existing_entity_references_pass_through(self) -> None:
        self.assertEqual(render_inline("Patterns &amp; Guide"), "Patterns &amp; Guide")
        self.assertEqual(render_inline("a &#8212; b"), "a &#8212; b")

    def test_bare_ampersand_is_still_escaped(self) -> None:
        self.assertEqual(render_inline("Tom & Jerry"), "Tom &amp; Jerry")

    def test_link_whose_text_is_a_code_span(self) -> None:
        out = render_inline("see [`LoanQdsController.java`](https://x.test/a.java) now")
        self.assertIn('<a href="https://x.test/a.java"><code>LoanQdsController.java</code></a>', out)
        self.assertNotIn("\x00", out)

    def test_no_control_characters_leak(self) -> None:
        out = render_inline("[`a`](u) and [`b`](v) and `c`")
        self.assertNotIn("\x00", out)

    def test_link_text_is_escaped(self) -> None:
        self.assertIn("&amp;", render_inline("[a & b](https://x.test)"))


class BlockTests(unittest.TestCase):
    def test_h1_becomes_the_page_title_once(self) -> None:
        out = render("# LOAN-1 — Title\n\nBody.\n")
        self.assertIn("<title>LOAN-1 — Title</title>", out)
        self.assertEqual(out.count("LOAN-1 — Title"), 2)  # title + header

    def test_h2_opens_a_section_and_h3_stays_inline(self) -> None:
        out = render("# T\n\n## One\n\n### Deep\n\n## Two\n")
        self.assertEqual(out.count("<section>"), 2)
        self.assertEqual(out.count("</section>"), 2)
        self.assertIn("<h3>Deep</h3>", out)

    def test_table(self) -> None:
        out = render("# T\n\n| A | B |\n| --- | --- |\n| 1 | `x` |\n")
        self.assertIn("<th>A</th>", out)
        self.assertIn("<td><code>x</code></td>", out)

    def test_fenced_code_is_escaped_and_keeps_language(self) -> None:
        out = render("# T\n\n```java\nList<String> a = null;\n```\n")
        self.assertIn('<code class="language-java">', out)
        self.assertIn("List&lt;String&gt; a = null;", out)

    def test_markdown_inside_a_fence_is_not_interpreted(self) -> None:
        out = render("# T\n\n```\n## not a heading\n- not a list\n```\n")
        self.assertNotIn("<h2>not a heading</h2>", out)
        self.assertNotIn("<li>not a list", out)

    def test_unordered_and_ordered_lists(self) -> None:
        out = render("# T\n\n- one\n- two\n\n1. first\n2. second\n")
        self.assertIn("<ul>", out)
        self.assertIn("<ol>", out)
        self.assertIn("<li>one", out)
        self.assertIn("<li>first", out)

    def test_nested_list(self) -> None:
        out = render("# T\n\n- outer\n  - inner\n- sibling\n")
        self.assertGreaterEqual(out.count("<ul>"), 2)
        self.assertIn("<li>inner", out)

    def test_thematic_break_uses_the_stylesheet_rule(self) -> None:
        self.assertIn('<hr class="rule">', render("# T\n\ntext\n\n---\n\nmore\n"))

    def test_paragraph_joins_wrapped_lines(self) -> None:
        out = render("# T\n\nfirst line\nsecond line\n")
        self.assertIn("<p>first line second line</p>", out)

    def test_output_is_self_contained(self) -> None:
        out = render("# T\n\nbody\n", css=":root { --x: 1; }")
        self.assertIn(":root { --x: 1; }", out)
        self.assertNotIn("<link", out)
        self.assertNotIn("src=\"http", out)

    def test_render_is_deterministic(self) -> None:
        source = "# T\n\n## S\n\n- a\n- b\n\n| H |\n| --- |\n| v |\n"
        self.assertEqual(render(source), render(source))


class CliTests(unittest.TestCase):
    def test_writes_sibling_html_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.md"
            plan.write_text("# T\n\n## S\n\nbody\n", encoding="utf-8")
            self.assertEqual(main(["--plan", str(plan)]), 0)
            self.assertTrue((Path(tmp) / "plan.html").is_file())

    def test_missing_plan_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["--plan", str(Path(tmp) / "nope.md")]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
