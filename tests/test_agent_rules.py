import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENTS_MD = ROOT / "AGENTS.md"
CLAUDE_MD = ROOT / "CLAUDE.md"
GEMINI_MD = ROOT / "GEMINI.md"

MAX_AGENTS_BYTES = 12000

SECRET_PATTERNS = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{35}")),
    ("openai_or_deepseek_key", re.compile(r"\bsk-[0-9A-Za-z\-_]{20,}")),
    ("github_pat", re.compile(r"\bgh[pousr]_[0-9A-Za-z]{30,}")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("telegram_bot_token", re.compile(r"\b\d{8,10}:[0-9A-Za-z_-]{35}\b")),
]


class TestAgentRules(unittest.TestCase):
    def test_agents_and_gemini_byte_equal(self):
        agents_bytes = AGENTS_MD.read_bytes()
        gemini_bytes = GEMINI_MD.read_bytes()
        self.assertEqual(
            agents_bytes,
            gemini_bytes,
            f"AGENTS.md ({len(agents_bytes)} bytes) != GEMINI.md ({len(gemini_bytes)} bytes)",
        )

    def test_claude_md_is_link_to_agents(self):
        raw = CLAUDE_MD.read_text(encoding="utf-8")
        self.assertEqual(
            raw.strip(),
            "@AGENTS.md",
            f"CLAUDE.md after strip is {raw.strip()!r}, expected '@AGENTS.md'",
        )

    def test_agents_first_line_points_to_hub_standards(self):
        lines = AGENTS_MD.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines, "AGENTS.md is empty")
        first = lines[0]
        self.assertTrue(
            first.startswith("Общие правила:"),
            f"AGENTS.md first line does not start with 'Общие правила:': {first!r}",
        )
        self.assertIn(
            r"C:\kdp\_hub\AGENT_STANDARDS.md",
            first,
            f"AGENTS.md first line missing hub standards path: {first!r}",
        )

    def test_agents_has_board_section_exactly_once(self):
        text = AGENTS_MD.read_text(encoding="utf-8")
        count = text.count("Доска и планы чата")
        self.assertEqual(
            count,
            1,
            f"Expected 'Доска и планы чата' once in AGENTS.md, found {count}",
        )

    def test_no_secrets_in_rule_files(self):
        for path in (AGENTS_MD, CLAUDE_MD, GEMINI_MD):
            text = path.read_text(encoding="utf-8")
            for name, pattern in SECRET_PATTERNS:
                match = pattern.search(text)
                self.assertIsNone(
                    match,
                    f"Potential secret ({name}) found in {path.name}",
                )

    def test_agents_size_within_limit(self):
        size = AGENTS_MD.stat().st_size
        self.assertLessEqual(
            size,
            MAX_AGENTS_BYTES,
            f"AGENTS.md size is {size} bytes, limit is {MAX_AGENTS_BYTES} bytes",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
