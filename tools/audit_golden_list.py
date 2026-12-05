"""Инвентаризация и проверка структуры эталонных случаев для ревьюера."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_INPUT_BYTES = 60 * 1024
ALLOWED_VERDICTS = {"approve", "rework", "reject", "false_positive"}
SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"(?i)(?:GEMINI_API_KEY|DB_PASS|DB_PASSWORD|MYSQL_PASSWORD|API_KEY)\s*=\s*\S+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def scan_secrets(text: str, rel_path: str) -> list[str]:
    """Возвращает список сработавших паттернов секретов в тексте."""
    hits: list[str] = []
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            hits.append(f"{rel_path}: matched {pat.pattern}")
    return hits


def validate_suite(suite_dir: Path, expected_count: int) -> tuple[list[dict], list[str]]:
    """Проверяет папку с кейсами (audit_golden или audit_golden_holdout)."""
    errors: list[str] = []
    cases: list[dict] = []

    if not suite_dir.is_dir():
        return cases, [f"Отсутствует папка {suite_dir}"]

    case_dirs = sorted(p for p in suite_dir.iterdir() if p.is_dir())
    if len(case_dirs) != expected_count:
        errors.append(f"{suite_dir.name}: ожидалось {expected_count} кейсов, найдено {len(case_dirs)}")

    for cdir in case_dirs:
        case_md = cdir / "case.md"
        input_dir = cdir / "input"
        expected_json = cdir / "expected.json"

        for req in (case_md, expected_json):
            if not req.is_file():
                errors.append(f"{cdir.name}: отсутствует {req.name}")
        if not input_dir.is_dir():
            errors.append(f"{cdir.name}: отсутствует папка input/")
            continue

        input_files = [p for p in input_dir.rglob("*") if p.is_file()]
        if not input_files:
            errors.append(f"{cdir.name}: папка input/ пуста")
        total_bytes = sum(p.stat().st_size for p in input_files)
        if total_bytes > MAX_INPUT_BYTES:
            errors.append(f"{cdir.name}: размер input/ {total_bytes} > {MAX_INPUT_BYTES}")

        for txt_file in [case_md, expected_json, *input_files]:
            if txt_file.is_file():
                content = txt_file.read_text(encoding="utf-8")
                errors.extend(scan_secrets(content, str(txt_file.relative_to(ROOT))))

        if expected_json.is_file():
            try:
                data = json.loads(expected_json.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                errors.append(f"{cdir.name}: невалидный expected.json ({exc})")
                continue
            for key in ("id", "verdict", "must_find", "must_not_claim"):
                if key not in data:
                    errors.append(f"{cdir.name}: в expected.json нет поля {key}")
            if data.get("verdict") not in ALLOWED_VERDICTS:
                errors.append(f"{cdir.name}: недопустимый verdict={data.get('verdict')!r}")
            if not isinstance(data.get("must_find"), list) or not data["must_find"]:
                errors.append(f"{cdir.name}: must_find должен быть непустым списком")
            if not isinstance(data.get("must_not_claim"), list) or not data["must_not_claim"]:
                errors.append(f"{cdir.name}: must_not_claim должен быть непустым списком")
            cases.append(
                {
                    "dir": cdir.name,
                    "id": data.get("id"),
                    "verdict": data.get("verdict"),
                    "input_bytes": total_bytes,
                }
            )

    return cases, errors


def main() -> int:
    golden_cases, g_err = validate_suite(ROOT / "tests" / "audit_golden", 8)
    holdout_cases, h_err = validate_suite(ROOT / "tests" / "audit_golden_holdout", 4)
    errors = g_err + h_err

    print(f"audit_golden: {len(golden_cases)} кейсов")
    for c in golden_cases:
        print(f"  - {c['dir']} [{c['verdict']}] ({c['input_bytes']} B)")
    print(f"audit_golden_holdout: {len(holdout_cases)} кейсов")
    for c in holdout_cases:
        print(f"  - {c['dir']} [{c['verdict']}] ({c['input_bytes']} B)")

    if errors:
        print("ОШИБКИ:", file=sys.stderr)
        for err in errors:
            print(f"  * {err}", file=sys.stderr)
        return 1
    print("OK: структура эталонов и скан секретов пройдены.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
