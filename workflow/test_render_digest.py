#!/usr/bin/env python3.15
"""Behavioral tests for the task-shaped digest renderer."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    from .render_digest import main, normalize_digest_markdown, render_digest
except ImportError:  # Direct execution from workflow/.
    from render_digest import main, normalize_digest_markdown, render_digest


SAMPLE = """# Daily Digest

*Spaces: LOAN · ENG*

## Act now

- **[ENG] Contract changed.** Why it matters. **Action:** Review it.
  [Source](https://example.test/eng)

## Architecture and contracts

- **[LOAN] New RFC.** No action.
  [RFC](https://example.test/rfc)
"""


class DigestRenderTests(unittest.TestCase):
    def test_legacy_h3_sections_are_promoted_only_without_h2(self) -> None:
        legacy = "# Digest\n\n### Act now\n\n- one\n"
        self.assertIn("## Act now", normalize_digest_markdown(legacy))
        mixed = "# Digest\n\n## Act now\n\n### Detail\n"
        self.assertIn("### Detail", normalize_digest_markdown(mixed))

    def test_renders_task_shaped_overview_navigation_and_action_section(self) -> None:
        page = render_digest(SAMPLE, css=":root { --test: 1; }")
        self.assertIn('aria-label="Digest overview"', page)
        self.assertIn('aria-label="Digest sections"', page)
        self.assertIn('href="#act-now"', page)
        self.assertIn('section[aria-labelledby="act-now"]', page)
        self.assertIn("<div class=\"stat-num\">2</div>", page)
        self.assertIn("<div class=\"stat-num\">2</div><div class=\"stat-label\">Source links", page)

    def test_preserves_security_accessibility_and_source_contract(self) -> None:
        page = render_digest(SAMPLE + "\n[bad](javascript:alert(1))\n")
        self.assertNotIn("javascript:", page)
        self.assertIn('class="skip-link" href="#digest-content"', page)
        self.assertIn("@media (prefers-reduced-motion: reduce)", page)
        self.assertIn("@media print", page)
        self.assertIn("edit the Markdown and re-render", page)

    def test_renders_malformed_links_as_text_without_counting_them(self) -> None:
        page = render_digest("# Digest\n\n[Malformed source](https://[)\n")
        self.assertIn("<p>Malformed source</p>", page)
        self.assertIn('<div class="stat-num">0</div><div class="stat-label">Source links</div>', page)

    def test_is_deterministic(self) -> None:
        self.assertEqual(render_digest(SAMPLE), render_digest(SAMPLE))

    def test_cli_writes_sibling_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            digest = Path(tmp) / "digest.md"
            digest.write_text(SAMPLE, encoding="utf-8")
            self.assertEqual(main(["--digest", str(digest)]), 0)
            self.assertTrue(digest.with_suffix(".html").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
