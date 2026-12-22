# Отчёт по задаче r36 — adapt в волне всегда draft/US/en_US и лимит расхода из хаба

Ветка: `r36` | База: `main` | Дифф: `coord/r36/diff.patch`

## 1. Что изменено (что было и что исправлено)
- `tools/wave_helper.py` (`build_wave_env`, `prepare`):
  - **Было:** в ветке `adapt` не выставлялись `ADAPT_STATUS`, `ADAPT_MARKET`, `ADAPT_LOCALE`; параметр `status` для `adapt` игнорировался; параметра `max_cost_usd` не было.
  - **Исправлено:**
    - в ветке `adapt` всегда выставляются `ADAPT_STATUS="draft"`, `ADAPT_MARKET="US"`, `ADAPT_LOCALE="en_US"` (плюс `ADAPT_FORCE` из параметра `force`, по умолчанию `"0"` — унаследованный `os.environ` их не перебивает);
    - если в `adapt` передан непустой `status != "draft"`, выбрасывается `ValueError` с понятным текстом (ветка `translate` не менялась — там по-прежнему `VALID_TRANSLATE_STATUSES = ("draft", "active")`);
    - добавлен параметр `max_cost_usd` (`--max-cost-usd` в `prepare`): если задан, валидируется как конечное число `>= 0` и записывается в `MAX_RUN_COST_USD` (для обеих веток — `adapt` и `translate`); если не задан, ключ `MAX_RUN_COST_USD` в `env` не добавляется.
- `tools/run_wave.ps1`:
  - **Было:** отсутствовал параметр `-MaxCostUsd`, в консольной строке волны `adapt` не выводился `status`.
  - **Исправлено:** добавлен `[string]$MaxCostUsd = ""` (при `$MaxCostUsd -ne ""` пробрасывается `--max-cost-usd $MaxCostUsd` в `wave_helper.py prepare`; параметр `-Status` уже прозрачно пробрасывался в helper и теперь в `adapt` при `-Status active` завершает запуск с ошибкой). В строку запуска волны `adapt` добавлен `status=$($prep.env.ADAPT_STATUS)`.
- `rewr-transl.py`:
  - **Было:** `ADAPT_STATUS = os.getenv("ADAPT_STATUS", "active").lower()`; в начале живого `adapt` значение `ADAPT_STATUS` не печаталось.
  - **Исправлено:** дефолт сменён на `"draft"` (`os.getenv("ADAPT_STATUS", "draft").lower()`). В `main()` в ветке `APP_MODE == "adapt"` при `not DRY_RUN` добавлено `LOGGER.info(f"ADAPT_STATUS={ADAPT_STATUS}")`. Для ручных запусков вне волны явный `ADAPT_STATUS=active` в `.env` остаётся доступным. Проверка `check_cost_limit` (`0` = без лимита) и остановка без повторов при достижении `MAX_RUN_COST_USD` (`rewr-transl.py:2967-2968, 3395-3405`) уже были реализованы — не менялись.
- `.env.example`:
  - **Было:** `ADAPT_STATUS=active`.
  - **Исправлено:** `ADAPT_STATUS=draft`.
- `tests/test_adapt_safety.py` и `tools/test_suites.ps1`:
  - Добавлен новый набор тестов (8 тестов `unittest`, без сети, БД и `.env`) и зарегистрирован в `tools/test_suites.ps1`.
- `docs/STATE.md` («Дорожная карта»):
  - Добавлена одна строка про `r36`.

## 2. Версии
- Изменений версий нет (`UNITS/SCALE/CHECKS` и промпты не менялись).

## 3. Тесты
- Компиляция и целевые тесты (`C:\kdp\shared\.venv\Scripts\python.exe`):
  - `py_compile rewr-transl.py tools\wave_helper.py tests\test_adapt_safety.py` — exit `0`
  - `tests\test_adapt_safety.py` — 8 tests OK (exit `0`)
  - `tests\test_run_wave.py` — все тесты пройдены (exit `0`)
  - `tests\test_adapt.py` — все тесты пройдены (exit `0`)
  - `tests\test_api_reliability.py` — все тесты пройдены (exit `0`)
- Полный прогон `tools\test_suites.ps1` (`C:\kdp\shared\.venv\Scripts\python.exe`):
  - Итог: `SUITES_TOTAL=21 SUITES_FAILED=0` (лог: `coord/r36/tests.txt`).
- Не проверялось: боевой прогон с БД и платным API (запрещено заданием).

## 4. Граничные случаи
| случай | тест | результат |
|---|---|---|
| Унаследованные `ADAPT_STATUS=active`, `ADAPT_MARKET=FR`, `ADAPT_LOCALE=fr_FR`, `ADAPT_FORCE=1` перебиваются на `draft`/`US`/`en_US`/`0` | `test_adapt_env_overrides_inherited_active_and_force` | passed |
| То же через CLI `wave_helper.py prepare --mode adapt` с `env` процесса | `test_adapt_cli_ignores_inherited_active` | passed |
| `status="active"`, `"archived"`, `"ACTIVE"` в `adapt` дают `ValueError`; `""` и `"draft"` разрешены | `test_adapt_rejects_active_and_other_non_draft_status` | passed |
| `run_wave.ps1 -Mode adapt -Status active -Ids 10` завершается с ошибкой | `test_run_wave_ps1_adapt_status_active_fails` | passed |
| Ветка `translate` не изменена (`draft` по умолчанию, `draft`/`active` разрешены) | `test_translate_status_unchanged` | passed |
| `-MaxCostUsd 0.5` даёт `MAX_RUN_COST_USD=0.5`, `"0"` даёт `"0"`, без параметра ключа нет | `test_max_cost_usd_passed_and_omitted` | passed |
| Некорректный `max_cost_usd` (`-0.1`, `abc`, `nan`, `inf`) даёт `ValueError` | `test_max_cost_usd_rejects_invalid_values` | passed |
| Дефолт `ADAPT_STATUS="draft"` и лог `ADAPT_STATUS=` в `rewr-transl.py`, `ADAPT_STATUS=draft` в `.env.example`, `-MaxCostUsd` в `run_wave.ps1` | `test_engine_default_and_env_example_and_ps1_param` | passed |

## 5. Данные / БД / эталоны
- БД не затрагивалась, платные API не вызывались, `.env` не изменялся.

## 6. Допущения
- В `tools/run_wave.ps1` параметр `-MaxCostUsd` объявлен как `[string]$MaxCostUsd = ""` (а не `[double]`), чтобы точно отличать «параметр не передан» (не добавлять `MAX_RUN_COST_USD` в `env`) от явного `0` (без лимита) и избежать проблем с локалью десятичного разделителя; числовая валидация выполняется в `wave_helper.py`.
- В `rewr-transl.py` защита для ручных запусков оставлена минимальной по заданию: дефолт `draft`, печать `ADAPT_STATUS=<значение>` при `not DRY_RUN`; явный `ADAPT_STATUS=active` в `.env` вне волны по-прежнему доступен.
- `C:\kdp\_hub\config\wave.yaml` не менялся (правит `co`): в `steps.rewrite.command` нужно добавить `-MaxCostUsd 0.50` (или значение из `rewrite.max_cost_usd`), например:
  `powershell -NoProfile -ExecutionPolicy Bypass -File tools\run_wave.ps1 -Mode adapt -Provider deepseek -IdsFile "{ids_in}" -IdsOut "{ids_out}" -MaxCostUsd 0.50 -Live -Yes`

## 7. Открытые вопросы
- нет.

## 8. Модель и эффективность
- Модель: `Gemini Helium (Medium)`
- Тесты прошли с первого раза: `да`
- Число кругов исправлений: `0`
- Расход лимита: `не виден`

## 9. Изменённые тесты
- Старые тесты не изменялись. Добавлен новый файл `tests/test_adapt_safety.py`.

## 10. Навыки
- Открыт и выполнен `.agents/skills/task-finish/SKILL.md`.
