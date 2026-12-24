# Отчёт по задаче r38 — AGENTS.md как единый источник правил; CLAUDE.md = `@AGENTS.md`

Ветка: `r38` | База: `main` | Дифф: `coord/r38/diff.patch`

## 1. Что изменено
- `AGENTS.md` (r38.1): заменена заглушка на полное содержимое прежнего `CLAUDE.md` (7690 байт) без изменений текста; первая строка — «Общие правила: C:\kdp\_hub\AGENT_STANDARDS.md — прочитать первым»; раздел «Доска и планы чата (co38, обязательно)» присутствует ровно один раз (уже был в `CLAUDE.md`, не дублировался); строки заглушки «Актуальные правила проекта: …» удалены.
- `CLAUDE.md` (r38.2): заменён на одну строку `@AGENTS.md` с переводом строки в конце (`\n`).
- `GEMINI.md` (r38.3): оставлен полной побайтной копией `AGENTS.md` (7690 байт, `SequenceEqual = True`).
- Документация (r38.4):
  - `docs/STATE.md` — обновлена строка в «Оперативном статусе» (источник правил — `AGENTS.md`, `CLAUDE.md` — ссылка, `GEMINI.md` — копия) и добавлена одна строка про `r38` в «Дорожную карту» (r38.7).
  - `docs/WORKFLOW.md` — добавлена строка «Правила проекта: единый источник — AGENTS.md; CLAUDE.md — ссылка на него (`@AGENTS.md`), GEMINI.md — побайтная копия».
  - `docs/audit_eval.md` — ссылка `CLAUDE.md` в порядке проведения экзамена заменена на `AGENTS.md`.
  - `skills/review_pack/SKILL.md` — в п. 6 на первое место поставлен `AGENTS.md` (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `docs/*`).
  - Историческая запись в `docs/HISTORY.md` (про `r23`) и эталонный файл `tests/audit_golden/case_08_clean_review_pack/input/summary.txt` не трогались.
- `tests/test_agent_rules.py` (новый, r38.6) и регистрация в `tools/test_suites.ps1`: проверяет побайтное равенство `AGENTS.md` и `GEMINI.md`, содержимое `CLAUDE.md` (`@AGENTS.md`), первую строку `AGENTS.md` (`Общие правила:` + `C:\kdp\_hub\AGENT_STANDARDS.md`), наличие раздела «Доска и планы чата» ровно один раз, отсутствие секретов (API-ключей) во всех трёх файлах и размер `AGENTS.md` ≤ 12000 байт.

## 2. Версии
- `UNITS/SCALE/CHECKS`, промпты не менялись; кэш не сбрасывается, платных вызовов нет.

## 3. Тесты
- Целевые: `C:\kdp\shared\.venv\Scripts\python.exe tests\test_agent_rules.py` — 6 OK (лог `coord/r38/tests.txt`).
- не запускалось: полный набор — делает accept.

## 4. Граничные случаи
| случай | тест | результат |
|---|---|---|
| Побайтное равенство `AGENTS.md` и `GEMINI.md` | `test_agents_and_gemini_byte_equal` | passed |
| `CLAUDE.md` после `strip()` == `@AGENTS.md` | `test_claude_md_is_link_to_agents` | passed |
| Первая строка `AGENTS.md` начинается с «Общие правила:» и содержит путь к `AGENT_STANDARDS.md` | `test_agents_first_line_points_to_hub_standards` | passed |
| Раздел «Доска и планы чата» ровно один раз | `test_agents_has_board_section_exactly_once` | passed |
| Нет секретов (regex API-ключей) в `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` | `test_no_secrets_in_rule_files` | passed |
| Размер `AGENTS.md` ≤ 12000 байт (фактически 7690 байт) | `test_agents_size_within_limit` | passed |

## 5. Данные / БД / эталоны
- БД, сеть, `.env`, платные API не использовались.

## 6. Допущения
- `plans\rewrite.md` в `_hub` не трогался (обновляет accept).
- Историческая запись в `docs/HISTORY.md` и фикстура `tests/audit_golden/case_08_clean_review_pack/input/summary.txt` оставлены без изменений, т.к. описывают прошлую задачу `r23`.

## 7. Открытые вопросы
- Код инструментов в `rewrite` (`tools\*.ps1`, `tools\*.py`): поиск по `CLAUDE.md|GEMINI.md` совпадений не нашёл — инструменты проекта эти файлы не читают и не пишут.
- Проверка хаба (r38.5, только чтение `C:\kdp\_hub\tools` и `C:\kdp\_hub\tests`, изменений в хабе не вносилось):
  - `C:\kdp\_hub\tools\oc_run.ps1:62` — промпт содержит `выполни по правилам CLAUDE.md` → **нужно перевести на `AGENTS.md`**.
  - `C:\kdp\_hub\tools\tests\test_kdp_paths_sweep.py:314,320,322` — использует `CLAUDE.md` как имя тестового файла в моках репозиториев (не проверяет текст правил `rewrite`, но при желании можно перевести на `AGENTS.md` для единообразия).
  - `inventory.py`, `kdp_agy_config.ps1`, `kdp_cutover.ps1` и их тесты (`test_inventory.py`, `test_kdp_agy_config.py`, `test_kdp_cutover.py`) работают с пользовательским `%USERPROFILE%\.gemini\GEMINI.md`, а не с проектным `GEMINI.md` — перевода не требуют.
  - Проверок раздела `co38` в `CLAUDE.md`/`GEMINI.md` в `C:\kdp\_hub\tools` и `C:\kdp\_hub\tests` не найдено.

## Изменённые тесты
- Существующие тесты не изменялись. Добавлен новый тест `tests/test_agent_rules.py` (зарегистрирован в `tools/test_suites.ps1`).

## Навыки
- Открыт `.agents/skills/task-finish/SKILL.md`.

## Модель и эффективность
- Тесты прошли с первого раза после правок: да; кругов исправлений: 0.
