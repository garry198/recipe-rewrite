"""Тесты r33 для tools/run_wave.ps1:
- Python берётся строго из venv (ошибка при отсутствии, без отката на PATH);
- -IdsOut создаёт файл с вставленными recipe_rewrite.id (UTF-8 без BOM) и печатает путь;
- в dry-run -IdsOut пишет пустой файл;
- при -Live с 0 вставок -IdsOut пишет пустой файл;
- без -IdsOut файл не создаётся и поведение прежнее;
- fallback по mtime (только с -AllowNewestFallback), если rewr-transl.py завершился после записи rewrite_ids_adapt_*.txt без финальной строки в логе.
Запуск: python tests/test_run_wave_ids_out.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
REAL_PS1 = HERE / "tools" / "run_wave.ps1"
REAL_HELPER = HERE / "tools" / "wave_helper.py"

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("OK   " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def make_mock_repo(root: Path, mock_rewr_code: str) -> Path:
    tools_dir = root / "tools"
    tools_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REAL_PS1, tools_dir / "run_wave.ps1")
    shutil.copy2(REAL_HELPER, tools_dir / "wave_helper.py")
    (root / "wave_exclude.txt").write_text("", encoding="utf-8")
    (root / "rewr-transl.py").write_text(mock_rewr_code, encoding="utf-8")
    return tools_dir / "run_wave.ps1"


def run_ps(ps1: Path, extra_args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ps1),
        *extra_args,
    ]
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def main() -> int:
    # 1. Статическая проверка: в run_wave.ps1 не осталось вызовов bare python
    ps1_text = REAL_PS1.read_text(encoding="utf-8-sig")
    check(
        "test_run_wave_no_bare_python_calls",
        "$prepJson = python " not in ps1_text
        and "python -u rewr-transl.py" not in ps1_text
        and "python $helper summarize" not in ps1_text
        and "C:\\kdp\\shared\\.venv\\Scripts\\python.exe" in ps1_text
        and "& $pythonExe @prepArgs" in ps1_text
        and "& $pythonExe -u rewr-transl.py" in ps1_text
        and "& $pythonExe $helper summarize" in ps1_text,
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # 2. Неверный путь к Python даёт понятную ошибку без отката на PATH
        bad_py = tmp_path / "missing_venv" / "python.exe"
        proc_bad_py = run_ps(
            REAL_PS1,
            ["-Ids", "100", "-PythonExe", str(bad_py)],
            cwd=HERE,
        )
        combined_bad = (proc_bad_py.stdout or "") + (proc_bad_py.stderr or "")
        check(
            "test_run_wave_invalid_python_exe_error",
            proc_bad_py.returncode != 0
            and "Python из venv не найден" in combined_bad
            and str(bad_py) in combined_bad,
            f"rc={proc_bad_py.returncode} out={combined_bad!r}",
        )

        # 3. LIVE-мок с вставками: -IdsOut создаёт файл с нужными ID (UTF-8 без BOM), родительская папка создаётся
        mock_live_ok = tmp_path / "repo_live_ok"
        ps1_live_ok = make_mock_repo(
            mock_live_ok,
            """
import os
from pathlib import Path

logs_dir = Path("logs")
logs_dir.mkdir(parents=True, exist_ok=True)
ids_file = logs_dir / "rewrite_ids_adapt_20261221_120000.txt"
ids_file.write_text("501\\n502\\n501\\n503\\n", encoding="utf-8")
print("2026-12-21 12:00:00 | INFO | [API] ID 101 | Порции: 4 -> 4")
print("2026-12-21 12:00:01 | INFO | Файл ID для cost-nutrients: logs\\\\rewrite_ids_adapt_20261221_120000.txt (3 ID)")
print("2026-12-21 12:00:02 | INFO | ИТОГО потрачено (оценка): $0.0010 USD")
""",
        )
        ids_out_live = tmp_path / "nested" / "dir" / "out_live.txt"
        proc_live = run_ps(
            ps1_live_ok,
            ["-Ids", "101", "-Live", "-Yes", "-PythonExe", sys.executable, "-IdsOut", str(ids_out_live)],
            cwd=mock_live_ok,
        )
        raw_live = ids_out_live.read_bytes() if ids_out_live.is_file() else b""
        check(
            "test_run_wave_ids_out_live_creates_file_and_prints_path",
            proc_live.returncode == 0
            and ids_out_live.is_file()
            and not raw_live.startswith(b"\xef\xbb\xbf")
            and raw_live.decode("utf-8") == "501\n502\n503\n"
            and f"Файл ID для cost-nutrients: {ids_out_live}" in (proc_live.stdout or ""),
            f"rc={proc_live.returncode} bytes={raw_live!r} out={proc_live.stdout!r} err={proc_live.stderr!r}",
        )

        # 4. Без -IdsOut файл не создаётся, поведение прежнее
        absent_out = tmp_path / "should_not_exist.txt"
        proc_no_param = run_ps(
            ps1_live_ok,
            ["-Ids", "101", "-Live", "-Yes", "-PythonExe", sys.executable],
            cwd=mock_live_ok,
        )
        check(
            "test_run_wave_without_ids_out_unchanged",
            proc_no_param.returncode == 0
            and not absent_out.exists()
            and "Файл ID для cost-nutrients:" not in (proc_no_param.stdout or ""),
            f"rc={proc_no_param.returncode} out={proc_no_param.stdout!r} err={proc_no_param.stderr!r}",
        )

        # 5. DRY_RUN с -IdsOut: пишет пустой файл и не копирует старый rewrite_ids_adapt_*.txt
        ids_out_dry = tmp_path / "dry_nested" / "out_dry.txt"
        proc_dry = run_ps(
            ps1_live_ok,
            ["-Ids", "101", "-PythonExe", sys.executable, "-IdsOut", str(ids_out_dry)],
            cwd=mock_live_ok,
        )
        raw_dry = ids_out_dry.read_bytes() if ids_out_dry.is_file() else b"MISSING"
        check(
            "test_run_wave_ids_out_dry_run_writes_empty_file",
            proc_dry.returncode == 0
            and ids_out_dry.is_file()
            and raw_dry == b""
            and f"Файл ID для cost-nutrients: {ids_out_dry}" in (proc_dry.stdout or ""),
            f"rc={proc_dry.returncode} bytes={raw_dry!r} out={proc_dry.stdout!r} err={proc_dry.stderr!r}",
        )

        # 6. LIVE-мок с 0 вставок: -IdsOut пишет пустой файл
        mock_live_zero = tmp_path / "repo_live_zero"
        ps1_live_zero = make_mock_repo(
            mock_live_zero,
            """
print("2026-12-21 12:05:00 | INFO | Потрачено: $0.0000 USD")
""",
        )
        ids_out_zero = tmp_path / "out_zero.txt"
        proc_zero = run_ps(
            ps1_live_zero,
            ["-Ids", "101", "-Live", "-Yes", "-PythonExe", sys.executable, "-IdsOut", str(ids_out_zero)],
            cwd=mock_live_zero,
        )
        raw_zero = ids_out_zero.read_bytes() if ids_out_zero.is_file() else b"MISSING"
        check(
            "test_run_wave_ids_out_live_zero_inserts_empty_file",
            proc_zero.returncode == 0
            and ids_out_zero.is_file()
            and raw_zero == b""
            and f"Файл ID для cost-nutrients: {ids_out_zero}" in (proc_zero.stdout or ""),
            f"rc={proc_zero.returncode} bytes={raw_zero!r} out={proc_zero.stdout!r} err={proc_zero.stderr!r}",
        )

        # 7. LIVE-мок, завершившийся после записи файла ID (без финальной строки в логе): fallback по mtime
        mock_live_fallback = tmp_path / "repo_live_fallback"
        ps1_live_fallback = make_mock_repo(
            mock_live_fallback,
            """
from pathlib import Path

logs_dir = Path("logs")
logs_dir.mkdir(parents=True, exist_ok=True)
(logs_dir / "rewrite_ids_adapt_20261221_121000.txt").write_text("701\\n702\\n", encoding="utf-8")
raise SystemExit(2)
""",
        )
        ids_out_fb = tmp_path / "out_fallback.txt"
        proc_fb = run_ps(
            ps1_live_fallback,
            ["-Ids", "201", "-Live", "-Yes", "-AllowNewestFallback", "-PythonExe", sys.executable, "-IdsOut", str(ids_out_fb)],
            cwd=mock_live_fallback,
        )
        raw_fb = ids_out_fb.read_bytes() if ids_out_fb.is_file() else b""
        check(
            "test_run_wave_ids_out_fallback_by_mtime_on_early_exit",
            proc_fb.returncode == 2
            and ids_out_fb.is_file()
            and not raw_fb.startswith(b"\xef\xbb\xbf")
            and raw_fb.decode("utf-8") == "701\n702\n"
            and f"Файл ID для cost-nutrients: {ids_out_fb}" in (proc_fb.stdout or ""),
            f"rc={proc_fb.returncode} bytes={raw_fb!r} out={proc_fb.stdout!r} err={proc_fb.stderr!r}",
        )

        # 8. Без -AllowNewestFallback свежий rewrite_ids_adapt_*.txt не используется
        ids_out_nofb = tmp_path / "out_nofallback.txt"
        proc_nofb = run_ps(
            ps1_live_fallback,
            ["-Ids", "201", "-Live", "-Yes", "-PythonExe", sys.executable, "-IdsOut", str(ids_out_nofb)],
            cwd=mock_live_fallback,
        )
        check(
            "test_run_wave_ids_out_no_fallback_without_flag",
            proc_nofb.returncode == 2
            and ids_out_nofb.is_file()
            and ids_out_nofb.read_bytes() == b"",
            f"rc={proc_nofb.returncode} out={proc_nofb.stdout!r} err={proc_nofb.stderr!r}",
        )

    print(
        f"\nИТОГО run_wave_ids_out: {'все тесты пройдены' if not fails else f'упало {len(fails)}: {fails}'}"
    )
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
