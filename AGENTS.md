Общие правила: C:\kdp\_hub\AGENT_STANDARDS.md — прочитать первым

# Правила проекта recipe-rewrite (`rw`)

Перед работой прочитай `tasks/rNN.md` (самое свежее невыполненное), `docs/STATE.md` и `docs/CONTRACTS.md`.

## 1. Окружение и команды
- Ветка задачи: `worker/rNN` от `main`, один коммит на подзадачу (`rNN.M: суть`). При доработках по замечаниям приёмки дополнять ту же ветку и пересобирать пакет. Слияние: `.\tools\merge_branch.ps1 worker/rNN` (делает владелец).
- Тесты: основной запуск через `.\tools\test_suites.ps1` (включая `tests\test_regressions.py`, `tests\test_name_normalize.py`, `tests\test_translate_wave.py`, `tests\test_translate_preflight.py`, `tests\test_units_golden.py`, `tests\test_units_de.py` и остальные наборы; golden-файлы в `tests\golden\*`), плюс `python -m py_compile rewr-transl.py checks.py`.
- Пакет ревью: `.\tools\make_review_pack.ps1 rNN` -> `reviews/rNN/` (`skills/review_pack/SKILL.md`).
- Кодировка логов в PowerShell 5.1: UTF-8 (`Out-File -Encoding utf8`), не `>` и `Tee-Object` без кодировки.

## 2. Где что лежит
- `tools/` — `run_wave.ps1`, `wave_helper.py`, `translate_preflight.py`, `rollback_translate.py`, `rollback_force.py`, `name_normalize.py`, `brand_cleanup.py`, `api_usage_report.py`, `test_suites.ps1`, `make_review_pack.ps1`, `merge_branch.ps1`, `setup_repo.ps1`.
- `locales/` — `dish_name.yaml`, `brand_neutral.yaml`, `vague_units.yaml`, `de_DE.yaml`, `fr_FR.yaml` (`cup_grams` для перевода в `de_DE.yaml` и `fr_FR.yaml`).
- `docs/` — `STATE.md` (состав, статус волн и актуальные версии кэша), `WORKFLOW.md`, `CONTRACTS.md`, `DB_SCHEMA.md`, `REFERENCE_IDS.md`, `DESIGN_LOCALES.md`.
- `logs/` — `force_report_*`, `rewrite_ids_adapt_*`, `rewrite_ids_translate_<locale>_<ts>.txt`, `preflight_<locale>_<ts>.csv`, `rewrite_update_log.csv`.
- `backups/` — `recipe_rewrite_force_<ts>.jsonl` (+ `.meta.json` перед `ADAPT_FORCE=1`), `translate_<locale>_<ts>.jsonl`.
- `api_usage.csv` — журнал расходов и токенов API (`account_label`, `key_fp`).

## 3. Волны, режим `translate` и контракт с `cost-nutrients`
- Волны запускает владелец через `tools\run_wave.ps1`: dry-run по умолчанию; ключи `-Live`, `-Mode adapt|translate`, `-Locale`, `-Ids`/`-IdsFile`, `-Status draft|active`, `-Yes`, `-Force`, `-Scale`, `-Exclude`. Помощник — `tools\wave_helper.py`.
- Предпроверка перевода (только `SELECT`, без API и записи): `tools\translate_preflight.py`.
- В режиме `translate`: `-Ids`/`-IdsFile` задают `recipe_rewrite.id` исходных `en_US`-строк; `id`-файлы пишутся отдельно на локаль (`logs\rewrite_ids_translate_<locale>_<ts>.txt`); `wave_exclude.txt` не применяется.
- Откат `translate`: `tools\rollback_translate.py` — запускать обязательно с `--backup` И `--ids-file` (по умолчанию dry-run, `--apply` для записи).
- Контракт `translate` с `cost-nutrients` (по `docs/CONTRACTS.md`): строка создаётся со статусом `draft` (`TRANSLATE_STATUS`), `needs_reprice=1`, `dish_cost_serves=serves`, КБЖУ копируются при `INSERT`, `dish_cost_local` не копируется (`NULL`), ключ `uq_recipe_market_variant`, идемпотентность через `LAST_INSERT_ID(id)`.

## 4. Ключевые факты, версии и запреты
- Каждое исправление поведения = новый тест в `tests/test_regressions.py` (с ID рецепта в имени).
- Версии кэша (текущие значения — в `docs/STATE.md`): меняешь логику `checks.py` -> поднять `CHECKS_VERSION`; масштабирование -> `SCALE_VERSION`; единицы/перевод -> `UNITS_VERSION` (смена версии = сброс кэша = платные вызовы API, указать в заметке).
- Промпты версионируются именем файла (`prompts/..._vN_M.txt`): старые версии не править и не удалять.
- Не запускать скрипт с боевым API-ключом и не делать вызовы Gemini без явного «можно запускать» (проверка — тесты и `DRY_RUN=true`).
- Минимальный diff: не трогать не названное в задании; не придумывать данные (вопросы писать в `worker_notes.md`).
- После задачи, меняющей поведение запуска, обновить `docs/STATE.md` («Оперативный статус», «Как проходит волна»).

## 5. Правила владельца (см. также `AGENT_STANDARDS.md` разд. 3, 7, 8)
- Точечные правки 1–5 рецептов не делаем — правим только системное (от ~20 рецептов).
- SQL-правки данных — только через PowerShell-скрипт (не вручную в phpMyAdmin); резервные копии — только затронутые строки по списку `id`.
- Команды для владельца начинаются с `cd "<полный путь>"`, git-команды с `-m "..."`, вывод в лог в `_hub\logs\` (`2>&1 | Out-File -Encoding utf8 <путь>`; `*>`, `>` и `Tee-Object` без кодировки не использовать: в PowerShell 5.1 дают UTF-16).
## Доска и планы чата (co38, обязательно)
1. Написал задачу `tasks\<чат>\<код>.md` → у неё есть карточка в статусе `todo` (`python tools\board.py sync-cards --skip-accepted --create`).
2. Начал выполнять → карточка `in_progress`; её ставит `start_task.ps1` сам, руками статус не менять.
3. Закрыл (`accept`) → карточка `done`; это делает `accept.ps1` сам.
4. В конце каждой сессии/задачи обнови `plans\<чат>.md` в `_hub`: 5–10 строк «делаю сейчас / дальше / жду кого или чего». Это обязательный последний пункт задачи перед коммитом.
5. Задачи наперёд (придуманы, но не начаты) — резерв `<префикс>-p<N>` в `tasks\<чат>\plan\` с полями `parent`, `order`, `depends_on`, `ready`, `created`; карточка `planned`. Запуск — `python tools\board.py promote-plan <резерв> <новый-код>`, отмена — `python tools\board.py drop-plan <резерв> --why "..."`.
6. Первым шагом работы (до чтения старой почты и до начала кода) выполни `python tools\board.py status --chat <я>` в `_hub` и прочитай результат; после этого читай только новые письма.
Имя `<чат>` — папка чата в `inbox` (`cost`, `rewrite`, `ingest`, `images`, `book`, `paperback`, `co`, `mv`, `planner`); шаблоны лежат в `_hub\plans\`.