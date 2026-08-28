#!/usr/bin/env python3
"""Behavioural tests for the markdown subset the plan renderer supports."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    from .render_plan import classify_heading, main, render, render_inline
except ImportError:  # Direct execution from workflow/.
    from render_plan import classify_heading, main, render, render_inline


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
        self.assertEqual(out.count("<section "), 2)
        self.assertEqual(out.count("</section>"), 2)
        self.assertIn('<h3 id="deep">', out)
        self.assertIn('href="#deep">Deep</a></h3>', out)

    def test_headings_have_stable_deduplicated_anchors(self) -> None:
        source = "# T\n\n## Proposed Design\n\n### Edge &amp; Cases\n\n## Proposed Design\n"
        first = render(source)
        second = render(source)
        self.assertIn('id="proposed-design"', first)
        self.assertIn('id="edge-cases"', first)
        self.assertIn('id="proposed-design-2"', first)
        self.assertEqual(first, second)

    def test_heading_identifiers_keep_underscores(self) -> None:
        out = render("# T\n\n## Rollback `cbp_document_trust_flow_enable`\n")
        self.assertIn("Rollback cbp_document_trust_flow_enable", out)
        self.assertIn('id="rollback-cbp-document-trust-flow-enable"', out)

    def test_navigation_is_semantic_and_keeps_full_sections_visible(self) -> None:
        out = render("# T\n\n## Summary\n\nall details\n\n## Rollback\n\nundo it\n")
        self.assertIn('<nav class="plan-nav" aria-label="Plan sections">', out)
        self.assertIn('href="#summary">Summary</a>', out)
        self.assertIn('href="#rollback">Rollback</a>', out)
        self.assertIn("<p>all details</p>", out)
        self.assertNotIn("<details", out)

    def test_semantic_categories_use_normalized_heading_words(self) -> None:
        cases = {
            "0. TL;DR": ("summary",),
            "Confirmed decisions and scope": ("decision",),
            "Proposed Design": ("decision",),
            "Milestone 1 — API": ("implementation",),
            "Implementation Steps": ("implementation",),
            "Execution sequence (forward order)": ("implementation",),
            "Risks & Open Questions": ("risks", "open-questions"),
            "Verification and Testing": ("verification",),
            "Rollback": ("rollback",),
            "Key Files": ("files",),
            "Affected files": ("files",),
        }
        for heading, expected in cases.items():
            with self.subTest(heading=heading):
                self.assertEqual(classify_heading(heading), expected)

    def test_similar_words_do_not_create_false_categories(self) -> None:
        for heading in (
            "A risky rollout detail",
            "Designing the API",
            "Questionnaire results",
            "File formats",
            "Test data",
            "SummaryGenerator internals",
        ):
            with self.subTest(heading=heading):
                self.assertEqual(classify_heading(heading), ())

    def test_explicit_status_verified_and_proposed_labels_are_rendered(self) -> None:
        source = (
            "# T\n\n"
            "Status: Ready for review\n\n"
            "> **Verified:** 12 tests passed\n\n"
            "**Proposed:** Add a retry.\n"
        )
        out = render(source)
        self.assertIn('data-label="status"', out)
        self.assertIn("Ready for review", out)
        self.assertIn('data-label="verified"', out)
        self.assertIn("12 tests passed", out)
        self.assertIn('data-label="proposed"', out)
        self.assertIn("Add a retry.", out)

    def test_verified_locally_label_is_supported(self) -> None:
        out = render("# T\n\n**Verified locally:** 130/130 green.\n")
        self.assertIn('<span class="plan-label-name">Verified locally</span>', out)

    def test_label_does_not_absorb_following_metadata_lines(self) -> None:
        out = render("# T\n\nStatus: Ready\n**Repo:** `/tmp/project`\n**Ticket:** ABC-1\n")
        self.assertIn('data-label="status"', out)
        self.assertIn("<code>/tmp/project</code>", out)
        self.assertEqual(out.count('data-label="status"'), 1)
        label = out[out.index('data-label="status"') : out.index("</p>") + 4]
        self.assertNotIn("Repo:", label)

    def test_unlabelled_claim_words_are_not_promoted(self) -> None:
        out = render("# T\n\nThis proposal is not verified yet.\n")
        self.assertNotIn('data-label="', out)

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

    def test_accessibility_and_print_contract(self) -> None:
        out = render("# T\n\n## Summary\n\nbody\n")
        self.assertIn('class="skip-link" href="#plan-content"', out)
        self.assertIn('<main id="plan-content" tabindex="-1">', out)
        self.assertIn(":focus-visible", out)
        self.assertIn("@media (prefers-reduced-motion: reduce)", out)
        self.assertIn("@media print", out)

    def test_fallback_without_title_or_sections(self) -> None:
        out = render("A standalone planning note.\n")
        self.assertIn("<title>Implementation plan</title>", out)
        self.assertIn("<p>A standalone planning note.</p>", out)
        self.assertIn("<strong>0</strong>", out)
        self.assertNotIn('<nav class="plan-nav"', out)

    def test_heading_and_navigation_text_are_escaped(self) -> None:
        out = render("# T\n\n## Risks <script>alert(1)</script>\n")
        self.assertNotIn("<script>", out)
        self.assertIn("Risks &lt;script&gt;alert(1)&lt;/script&gt;", out)

    def test_executable_link_schemes_are_not_rendered_as_links(self) -> None:
        out = render_inline("[unsafe](javascript:evil)")
        self.assertNotIn("javascript:", out)
        self.assertEqual(out, "unsafe")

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
