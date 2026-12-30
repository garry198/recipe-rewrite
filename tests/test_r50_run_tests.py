import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestRunner(unittest.TestCase):
    def run_suites(self, *sources):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fake project"
            tools = root / "tools"
            tools.mkdir(parents=True)
            runner = tools / "run_tests.ps1"
            shutil.copyfile(Path(__file__).resolve().parents[1] / "tools" / runner.name, runner)
            names = []
            for i, source in enumerate(sources):
                name = f"suite{i}.py"
                (root / name).write_text(source, encoding="utf-8")
                names.append(repr(name))
            (tools / "test_suites.ps1").write_text("@(" + ",".join(names) + ")", encoding="ascii")
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(runner), "-Python", sys.executable],
                cwd=tmp, capture_output=True, encoding="utf-8", timeout=45,
            )
            lines = result.stdout.splitlines()
            self.assertTrue(lines, result.stderr)
            self.assertNotRegex("\n".join(lines[:-1]), r"\d+ (passed|failed)")
            self.assertEqual(len(re.findall(r"(?m)^suite\d+\.py exit=", result.stdout)),
                             len(sources), result.stdout)
            return result.returncode, lines[-1], result.stdout

    def test_success(self):
        code, summary, _ = self.run_suites(
            "print('OK one\\nOK two')",
            "import sys; print('Ran 4 tests in 0s\\n\\nOK', file=sys.stderr)",
        )
        self.assertEqual((code, summary), (0, "6 passed"))

    def test_continue_after_failure(self):
        code, summary, output = self.run_suites(
            "print('OK one\\nFAIL ошибка\\nFAIL two\\n99 passed, 8 failed'); exit(7)",
            "print('OK later\\nOK last')",
        )
        self.assertIn("ошибка", output)
        self.assertIn("suite0.py exit=7", output)
        self.assertIn("suite1.py exit=0", output)
        self.assertEqual((code, summary), (1, "2 failed, 3 passed"))

    def test_fallback(self):
        code, summary, _ = self.run_suites("pass", "raise SystemExit(3)")
        self.assertEqual((code, summary), (1, "1 failed, 1 passed"))

    def test_unittest_errors(self):
        code, summary, _ = self.run_suites(
            "import sys; print('FAIL: case\\nRan 5 tests in 0s\\n\\n"
            "FAILED (failures=2, errors=1)', file=sys.stderr); sys.exit(1)"
        )
        self.assertEqual((code, summary), (1, "3 failed, 2 passed"))


if __name__ == "__main__":
    unittest.main()
