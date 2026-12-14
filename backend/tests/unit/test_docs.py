"""The README is the office manager's Monday page: short, plain, no commands. Links in the docs must not break."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
README = ROOT / "README.md"
LIVE_SITE = "https://stuck-candidates-seven.vercel.app/"
MAX_WORDS = 300
# Words she should never meet on her page; word boundaries so "report" is not caught by "repo".
BANNED = {
    "JSON": r"\bjson\b",
    "header": r"\bheaders?\b",
    "X-Rules": r"\bx-rules\b",
    "Python": r"\bpython\w*",
    "MB of memory": r"\bmb of memory\b",
    "config": r"\bconfig\w*",
    "repo": r"\brepo(s|sitory|sitories)?\b",
    "clone": r"\bclon(e|es|ed|ing)\b",
    "CLI": r"\bcli\b",
}
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def _docs() -> list[Path]:
    return [README, *sorted((ROOT / "docs").rglob("*.md"))]


def _anchors(page: Path) -> set[str]:
    """GitHub's heading anchors: lower case, punctuation dropped, spaces to hyphens."""
    headings = re.findall(r"^#+\s+(.+?)\s*$", page.read_text(encoding="utf-8"), flags=re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.text = README.read_text(encoding="utf-8")

    def test_at_most_300_words(self):
        words = len(self.text.split())
        self.assertLessEqual(words, MAX_WORDS, f"README.md has {words} words")

    def test_no_fenced_code_block(self):
        fences = [line for line in self.text.splitlines() if line.lstrip().startswith(("```", "~~~"))]
        self.assertEqual(fences, [])

    def test_no_banned_words(self):
        found = [word for word, pattern in BANNED.items() if re.search(pattern, self.text, flags=re.I)]
        self.assertEqual(found, [])

    def test_names_the_live_site(self):
        self.assertIn(LIVE_SITE, self.text)


class LinksTest(unittest.TestCase):
    def test_every_relative_link_points_at_something_that_exists(self):
        broken = []
        for page in _docs():
            for target in LINK.findall(page.read_text(encoding="utf-8")):
                if re.match(r"[a-z]+:", target):  # https:, mailto: and so on
                    continue
                path, _, anchor = target.partition("#")
                dest = (page.parent / path).resolve() if path else page
                if not dest.exists():
                    broken.append(f"{page.relative_to(ROOT)}: {target}")
                elif anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
                    broken.append(f"{page.relative_to(ROOT)}: {target} (no such heading)")
        self.assertEqual(broken, [])

    def test_the_check_finds_a_broken_link(self):
        """Guards the guard: the link pattern must match the links these pages use."""
        self.assertEqual(LINK.findall("See [limits](KNOWN_LIMITS.md#size) and [site](https://x.y/)."),
                         ["KNOWN_LIMITS.md#size", "https://x.y/"])


if __name__ == "__main__":
    unittest.main()
