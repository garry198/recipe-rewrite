"""Тесты r37: атомарный -IdsOut, -AllowNewestFallback, wave_name в usage.jsonl. Офлайн."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))

REAL_PS1 = HERE / "tools" / "run_wave.ps1"
REAL_HELPER = HERE / "tools" / "wave_helper.py"

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("OK   " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def make_repo(root: Path, code: str) -> Path:
    tools_dir = root / "tools"
    tools_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REAL_PS1, tools_dir / "run_wave.ps1")
    shutil.copy2(REAL_HELPER, tools_dir / "wave_helper.py")
    (root / "wave_exclude.txt").write_text("", encoding="utf-8")
    (root / "rewr-transl.py").write_text(code, encoding="utf-8")
    return tools_dir / "run_wave.ps1"


def run_ps(ps1: Path, args: list[str], cwd: Path):
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), *args],
        cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def live_args(out: Path) -> list[str]:
    return ["-Ids", "101", "-Live", "-Yes", "-PythonExe", sys.executable, "-IdsOut", str(out)]


MOCK_OK = """
from pathlib import Path
Path("logs").mkdir(exist_ok=True)
Path("logs/rewrite_ids_adapt_20261221_120000.txt").write_text("501\\n502\\n501\\n", encoding="utf-8")
print("2026-12-21 12:00:01 | INFO | Файл ID для cost-nutrients: logs\\\\rewrite_ids_adapt_20261221_120000.txt (2 ID)")
"""
MOCK_ZERO = 'print("nothing inserted")\n'
MOCK_NOLINE = """
from pathlib import Path
Path("logs").mkdir(exist_ok=True)
Path("logs/rewrite_ids_adapt_20261221_121000.txt").write_text("701\\n702\\n", encoding="utf-8")
"""


def tmp_leftovers(d: Path) -> list[str]:
    return [p.name for p in d.iterdir() if ".tmp-" in p.name]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)

        repo = t / "ok"
        ps1 = make_repo(repo, MOCK_OK)
        out_dir = t / "out"
        out = out_dir / "ids.txt"
        p = run_ps(ps1, live_args(out), repo)
        check("test_ids_out_atomic_writes_whole_file_no_tmp",
              p.returncode == 0 and out.read_bytes() == b"501\n502\n" and not tmp_leftovers(out_dir),
              f"rc={p.returncode} {p.stdout!r} {p.stderr!r}")

        out.write_text("old\n", encoding="utf-8")
        p = run_ps(ps1, live_args(out), repo)
        check("test_ids_out_rerun_replaces_existing_file",
              p.returncode == 0 and out.read_bytes() == b"501\n502\n" and not tmp_leftovers(out_dir),
              f"rc={p.returncode} {p.stderr!r}")

        repo0 = t / "zero"
        ps0 = make_repo(repo0, MOCK_ZERO)
        out0 = out_dir / "zero.txt"
        p = run_ps(ps0, live_args(out0), repo0)
        check("test_ids_out_empty_file_on_zero_inserts",
              p.returncode == 0 and out0.read_bytes() == b"", f"rc={p.returncode} {p.stderr!r}")

        # сбой записи/замены: целевой путь - каталог, замена невозможна
        bad_target = out_dir / "is_a_dir"
        bad_target.mkdir()
        p = run_ps(ps1, live_args(bad_target), repo)
        check("test_ids_out_failure_leaves_no_tmp_and_no_truncated_target",
              p.returncode != 0 and bad_target.is_dir() and not any(bad_target.iterdir())
              and not tmp_leftovers(out_dir),
              f"rc={p.returncode} left={tmp_leftovers(out_dir)} {p.stderr!r}")

        repof = t / "fb"
        psf = make_repo(repof, MOCK_NOLINE)
        outf = t / "fb.txt"
        p = run_ps(psf, live_args(outf), repof)
        check("test_no_newest_fallback_without_flag",
              p.returncode == 0 and outf.read_bytes() == b"" and "AllowNewestFallback" in (p.stdout + p.stderr),
              f"rc={p.returncode} {p.stdout!r} {p.stderr!r}")
        outf2 = t / "fb2.txt"
        p = run_ps(psf, live_args(outf2) + ["-AllowNewestFallback"], repof)
        check("test_newest_fallback_with_flag",
              p.returncode == 0 and outf2.read_bytes() == b"701\n702\n", f"rc={p.returncode} {p.stderr!r}")

    import hub_usage_ledger as hl

    kw = dict(run_id="r", app_mode="adapt", model="m", thinking_level=None, input_tokens=1,
              cached_content_tokens=0, tool_use_prompt_tokens=0, answer_tokens=1, thinking_tokens=0,
              billable_output_tokens=1, total_tokens=2, cost_usd=0.0, pricing_known=True,
              pricing_source="x", recipe_ids=[1], account="main", key_fp="fp")
    with mock.patch.dict(os.environ, {"WAVE_NAME": " w1 "}):
        ev = hl.build_usage_event(**kw)
    check("test_wave_name_present_when_env_set", ev.get("wave_name") == "w1", str(ev.get("wave_name")))
    env = {k: v for k, v in os.environ.items() if k != "WAVE_NAME"}
    with mock.patch.dict(os.environ, env, clear=True):
        ev = hl.build_usage_event(**kw)
    check("test_wave_name_absent_without_env", "wave_name" not in ev)
    with mock.patch.dict(os.environ, {"WAVE_NAME": "   "}):
        ev = hl.build_usage_event(**kw)
    check("test_wave_name_absent_when_blank", "wave_name" not in ev)
    with mock.patch.dict(os.environ, {"WAVE_NAME": "x" * 100}):
        ev = hl.build_usage_event(**kw)
    check("test_wave_name_truncated_to_64", ev.get("wave_name") == "x" * 64)

    print(f"\nИТОГО r37: {'все тесты пройдены' if not fails else f'упало {len(fails)}: {fails}'}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
