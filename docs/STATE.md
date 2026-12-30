# Текущее состояние (baseline = rewr-transl_22, CHECKS c15, Python 3.14)

## Что работает
- Окружение: **Python 3.14** (`.venv`), зависимости закреплены в `requirements.txt`.
- Рерайт EN: промпт v3_8 (r46, независимые формулировки) + детерминированная пред/постобработка (масштабирование к 4 порциям при >8, склейка строк,
  бренды, ссылки на рецепты, безопасные температуры 165/160°F, проверки prep/form/style, строгий режим + автоисправление).
- Перевод FR/DE: плейсхолдеры `[[Q#]]/[[T#]]`, конвертация единиц, термостат духовки, валидация перевода.
- Кэш по хэшу (промпт, модель, порции, режим, локаль, версии UNITS/SCALE/CHECKS + отклонения политики масштабирования), учёт токенов `api_usage.csv`.
- 14 наборов тестов (`tools/test_suites.ps1`), без БД и API.

## Известные проблемы
1. Расчёт стоимости не сходится с биллингом Google (≈$0.0022/рецепт в логе). Нужны токены и сумма из консоли Google.
2. Перевод только FR; немецкого нет. Локаль зашита в код (словарь, `OVEN_MAP`, `CUP_GRAMS`), не в данных.
3. Кэш — JSON с ключом по хэшу промпта: любая правка текста промпта обнуляет кэш.

## Дорожная карта (порядок)
- r50 — `tools/run_tests.ps1` запускает все наборы из `tools/test_suites.ps1`, выводит общий итог проверок и возвращает 1 при сбое.
- r49 — adapt с явными ADAPT_IDS без force выгружает существующие draft и новые ID с учётом исключений. DRY_RUN и PILOT показывают количество без файла ID.
- r48 — SOURCE_OVERLAP от 8 слов без стандартных фраз, чисел и единиц. Причины в run.log и summary.md, JSON при OVERLAP_REPAIR_DEBUG=1. CHECKS c15 сбрасывает основной кэш, возможны повторные платные вызовы.
- r47 — adapt (Gemini/DeepSeek) исправляет совпадения один раз при OVERLAP_REPAIR=1 и OVERLAP_REPAIR_MIN_WORDS=8 по умолчанию. CHECKS c14 сбрасывает основной кэш, возможны повторные платные вызовы. Ответы исправления v1 кэшируются отдельно.
- r46 — v3_8 и CHECKS c13 меняют ключ кэша. В adapt SOURCE_OVERLAP предупреждает от 8 слов без пропуска рецепта, офлайн-проверка доступна в tools/scan_source_overlap.py.
- r45 — квота Gemini учитывает события без дублей и открытые резервы, лимит волны учитывает резервы текущего запуска до 24 часов. Проверены границы тарифов DeepSeek.
- r44 — тарифы v2 по времени события, остановка платных запросов без цены и запись usage.jsonl через общую блокировку.
- r01 — инвентаризация БД и контрактов (без кода) (**слита** в `main`)
- r02 — промпт v3_5 как дефолт (дубликат v3_6 удалён), порог масштабирования 8, тесты (**слита** в `main`)
- r03 — дизайн-документ «локали как данные» (`locales/fr_FR.yaml`, `de_DE.yaml`): словарь, меры, духовка, форматы записи (**слита** в `main`)
- r04 — реализация слоя локалей, FR переносится без изменения результата (регресс по логам) (**слита** в `main`)
- r05 — DE: промпт, меры (г/мл, EL/TL, Prise), духовка (Ober-/Unterhitze, Umluft), тесты (**слита** в `main`)
- r06 — режим `adapt`: `recipes3` → рерайт → `INSERT` в `recipe_rewrite` + контракт `cost-nutrients` (**слита** в `main`); `CHECKS c10`
- r07 — выбор целевого числа порций без дробных яиц (`choose_target_servings`, `SCALE_VERSION s21` — сброс кэша) (**слита** в `main`)
- r08 — пропуск рецептов со ссылкой на другой рецепт (`SKIP_RECIPE_REFS=1`, `has_recipe_ref`) (**слита** в `main`)
- r09 — переделка рерайтов с потерянными количествами: backup, `rollback_force.py`, отчёт `force_report` (**слита** в `main`)
- r10 — учёт аккаунта и контекста запуска в `api_usage.csv` (`GEMINI_ACCOUNT_LABEL`, дефолт `"main"` — согласовано с `cost-nutrients (q41.8)` и `Book Pipeline`, `key_fp`, `api_usage_report.py`; **слита** в `main`)
- r11 — надёжность процесса: тесты перед слиянием (`tools/test_suites.ps1`), повтор API + split, лимит `MAX_RUN_COST_USD` (**слита** в `main`)
- r11b — регламент сдачи (`AGENTS.md`, шаблон `worker_notes.md`, `merge_resolution.patch`) и эталонный набор (`docs/REFERENCE_IDS.md`) (**слита** в `main`)
- r11c — защита FORCE: `FORCE_KEEP_DISH_NAME=1`, `RESCALE_SKIP_PAREN_QTY=1`, `SCALE_VERSION s22` (сброс кэша) (**слита** в `main`)
- r11d — обновление стартовых файлов для ИИ (`STATE.md`, `AGENTS.md`, `WORKFLOW.md`) (**слита** в `main`)
- r12 — расплывчатые единицы без веса (`locales/vague_units.yaml`, `v3_6`, `UNITS u3`, `CHECKS c11`) и защита выпечки в форме (`RESCALE_SKIP_BAKEWARE=1`, `SCALE s23`) (**слита** в `main`)
- r13 — запуск волны одной командой (`tools/run_wave.ps1`, `wave_exclude.txt`, `logs/waves/<ts>/summary.md`) (**слита** в `main`)
- r14 — прогресс волны в консоли (`run_wave.ps1` + строка прогресса по рецептам) и быстрый отказ при исчерпании месячного лимита Google / 3 подряд неудавшихся батчах (**слита** в `main`)
- r15 — тихая консоль волны (фильтр в `run_wave.ps1`, `ConsoleLogFilter` и файловый лог в `rewr-transl.py`) и передача `env` через `env.json` (`--env-file`) в `summarize` (**слита** в `main`)
- r16 — правки по независимому ревью без смены версий кэша: точные дроби в скобках, меры упаковок/банок, конфликт метрики и US (>15%), нормализация NBSP + защита парсинга, запись ID-файла до `commit()`, политика масштабирования в `run_hash` без инвалидации, закрепление `requirements.txt` и аудиты БД (**слита** в `main`)
- r17 — очистка брендов (`tools/brand_cleanup.py`, `locales/brand_neutral.yaml`, тесты) (**слита** в `main`)
- r18 — нормализация названия блюда при записи в БД (`tools/name_normalize.py`, `locales/dish_name.yaml`: `Low-Carb`, Title Case для ALL CAPS, малые слова, аббревиатуры) без смены версий кэша (**слита** в `main`)
- r19 — перевод книги (`fr_FR`/`de_DE`): `normalize_dish_name` с полными правилами только для `en_US`, `-Mode translate` в `tools/run_wave.ps1`, компактный бэкап + `tools/rollback_translate.py`, предпроверка `tools/translate_preflight.py` (**слита** в `main`)
- r20 — перевод: 23 новых `cup_grams` в `de_DE.yaml`/`fr_FR.yaml` и двухпроходный поиск продукта после запятой/скобок (в `worker/r20`)
- r33 — `tools/run_wave.ps1`: вызовы Python строго из venv (`-PythonExe`, по умолчанию `C:\kdp\shared\.venv\Scripts\python.exe`, явная ошибка при отсутствии) и параметр `-IdsOut <путь>` (UTF-8 без BOM, печать `Файл ID для cost-nutrients: <путь>`, в dry-run пустой файл)
- r34 — починены 3 падавших набора тестов (`test_hub_ledger.py`: добавлено поле `provider` в `REQUIRED_FIELDS`; `test_deepseek_pilot.py`: регистрация модуля в `sys.modules` до `exec_module`; `test_translate_wave.py`: обновлена проверка охраны `create_translate_backup` с `not PILOT_MODE`)
- r35 — добавлен навык агента `.agents/skills/task-finish/SKILL.md` для завершения задач проекта rewrite (сверка по diff, тесты, отчёт, коммит без merge)
- r36 — защита `adapt` в волне: всегда `ADAPT_STATUS=draft`/`ADAPT_MARKET=US`/`ADAPT_LOCALE=en_US`, запрет `-Status active` для adapt, дефолт `ADAPT_STATUS=draft` в `rewr-transl.py` и `.env.example`, печать `ADAPT_STATUS=<значение>` в живом adapt, параметр `-MaxCostUsd` → `MAX_RUN_COST_USD` в `tools/run_wave.ps1` и `tools/wave_helper.py`
- r37 — `-IdsOut` в `tools/run_wave.ps1` пишется атомарно (tmp + Replace/Move), fallback на свежий `rewrite_ids_*.txt` только с `-AllowNewestFallback`, необязательное поле `wave_name` (из `WAVE_NAME`, ≤64) в `usage.jsonl`
- r38 — `AGENTS.md` стал единым источником правил проекта (`CLAUDE.md` = `@AGENTS.md`, `GEMINI.md` — побайтная копия), обновлены ссылки в документации и добавлен тест `tests/test_agent_rules.py`
- r39+r42 — CHECKS c12 меняет ключ кэша c11. Предупреждения SAFETY_TEMP и BRAND пишутся в лог и CSV Warnings без пропуска рецепта. Добавлены офлайн-сканер и тесты на ложные срабатывания.
- r41 — при записи en_US убираются Keto и конечное Recipe, Low-Carb сохраняется. Для существующих строк US доступен tools/clean_titles.ps1 (по умолчанию dry-run).
- r43 — очистка en_US убирает отдельное Recipe по всей строке и лишние разделители, сохраняет смешанный регистр и составные названия Recipe Box/Book/Card/Collection/Index. Dry-run выводит группы дублей в logs/clean_titles_<ts>_dups.csv.
- r21 (отложено) — кэш: SQLite с `policy-version` (идея из ветки Book Pipeline, `rescale_cache.py`)
- r22 (отложено) — таксономия единиц в YAML (идея из `units.yaml`/`measures.py`), строгие проверки дробных штучных позиций

## Оперативный статус (на 2026-11-25)

- Правила проекта вынесены в `AGENTS.md` (единый источник; `CLAUDE.md` — ссылка `@AGENTS.md`, `GEMINI.md` — побайтная копия) и `skills/review_pack/SKILL.md` (ядро: `C:\kdp\_hub\AGENT_STANDARDS.md`).

**Адаптация `recipes3` → `recipe_rewrite` (волны A–F):**
- Волны **A–F** проведены через `tools/run_wave.ps1` (`r13–r15` слиты в `main`); кэш волн A–F в `gemini_cache/` сохранён и остаётся валидным (версии `u3/s23/c11` не менялись).
- **Очередь ручных ID** (`wave_exclude.txt` / требуют ручной обработки): `1570, 2261, 4865, 4877, 4897, 4920, 4967, 5025, 5067, 5102`.
- Проведены read-only аудиты по БД: `logs/audit_paren_measures.csv`, `logs/audit_vague_with_measure.csv`, `logs/audit_metric_conflicts.csv` (данные не правились).

**Переделка старых рерайтов (`FORCE`, источники без количеств):**
- Первая волна 23 строки: 22 `active`, `1622` `draft` (нужен продукт «keto bread mix» в `cost-nutrients`).
- Волна B (`recipes3.id` `1796, 2408, 2499, 2505, 3801, 3813` → `recipe_rewrite.id` `4364, 4938, 5031, 5037, 8432, 8444`): записана.

**Открыто / отложено:**
- Отложено: SQLite-кэш (`r17`), таксономия единиц (`r18`), правки `rollback_force.py`, `translate serves`, учёт упавших запросов, проверка идентичности ингредиентов в `fidelity`, округление сетки дробей.
- Расхождение биллинга Google с оценкой (в `api_usage.csv` пишутся `account_label`/`key_fp`).
- DE на живом API не пробовали.

## Как проходит волна
1. Dry-run (по умолчанию `DRY_RUN=1`, `.env` не правится, исключения берутся из `wave_exclude.txt`):
   `.\tools\run_wave.ps1 -Ids "2248,2250,..."` (или `-IdsFile wave_a.txt` / `-Limit 10`, при переделке добавить `-Force`, при другом размере порций `-Scale N`).
2. Проверить `logs\waves\<ts>\summary.md` (и `logs\force_report_*.md` при `-Force`), затем выполнить боевой запуск из кэша:
   `.\tools\run_wave.ps1 -Ids "2248,2250,..." -Live` (при отсутствии предшествующего dry-run скрипт запросит подтверждение `y/N`).
3. Записанные `recipe_rewrite.id` взять из `logs/rewrite_ids_adapt_<ts>.txt` (путь указан в `summary.md`) и отправить в `cost-nutrients` через `_hub`.
4. `cost-nutrients` считает КБЖУ и цену (`needs_reprice` → `0`).
5. Claude проверяет КБЖУ и цены; активацию (`UPDATE status='active'`) и правки текста выполняет только владелец.
6. Откат `FORCE`: `tools/rollback_force.py` по `backups/recipe_rewrite_force_<ts>.jsonl` (`dry-run` по умолчанию, `--apply` для записи).

### Порядок перевода книги (`fr_FR` / `de_DE`)
1. Предпроверка без API (только `SELECT`): `python tools/translate_preflight.py --ids-file book_ids.txt --locale fr_FR` (или `de_DE`) — проверить `logs/preflight_<locale>_<ts>.csv` и топ-20 отсутствующих слов `cup_grams`.
2. Dry-run (`-Ids`/`-IdsFile` = `recipe_rewrite.id` исходных `en_US` строк, `-Status` по умолчанию `draft`, `wave_exclude.txt` не применяется):
   `.\tools\run_wave.ps1 -Mode translate -Locale fr_FR -IdsFile book_ids.txt`
3. Проверить `logs\waves\<ts>\summary.md`, затем боевой запуск:
   `.\tools\run_wave.ps1 -Mode translate -Locale fr_FR -IdsFile book_ids.txt -Live`
   Перед записью создаётся бэкап `backups/translate_<locale>_<ts>.jsonl`, а ID для `cost-nutrients` пишутся до `commit()` в `logs/rewrite_ids_translate_<locale>_<ts>.txt`.
4. Передать `logs/rewrite_ids_translate_<locale>_<ts>.txt` (указан в `summary.md`) в `cost-nutrients`; после расчёта цен владелец активирует строки (`status='active'`).
5. Откат волны `translate`: `python tools/rollback_translate.py --backup backups/translate_<locale>_<ts>.jsonl --ids-file logs/rewrite_ids_translate_<locale>_<ts>.txt` (`dry-run` по умолчанию, `--apply` для записи).

### Выбор провайдера для адаптации

- `tools/run_wave.ps1 -Mode adapt` поддерживает `-Provider gemini` и `-Provider deepseek`. По умолчанию используется Gemini. Для переключения следующей волны передайте нужный параметр.
- Решение от 18.12.2026. Для ближайшей партии из 100+ ожидающих рецептов выбран DeepSeek Flash. Для запуска нужен точный список `recipes3.id` от владельца или ingest после фильтрации дублей. agy запускается в видимом окне.
- Штатный порядок для согласованного файла ID. Сначала dry-run с `-Provider deepseek`, затем сверка сводки и запуск с `-Live` на том же списке с тем же провайдером. Dry-run может расходовать бюджет API. `-Pilot` предназначен для сравнения и всегда блокирует запись в БД.
- Ориентир по пилоту от 18.12.2026. DeepSeek обработал 19 из 20 запрошенных ID за $0.005558 по журналу API. Базовый прогноз вне пика — $0.028 на 100 входных ID. При сопоставимых токенах ориентир с учётом пикового тарифа и возможного отсутствия кэша провайдера — до $0.064 на 100 ID.

### Пилот провайдера (`-Pilot`, Gemini vs DeepSeek)
1. Выборка 50 ID лежит в `logs/pilot/ids50.txt` (воспроизводимый `SELECT` без записи).
2. Запуск пилота для каждого провайдера (запись в `recipe_rewrite` запрещена даже при `-Live`):
   - Gemini: `.\tools\run_wave.ps1 -Mode adapt -IdsFile logs\pilot\ids50.txt -Pilot -Provider gemini`
   - DeepSeek (`deepseek-flash`, ключ `DEEPSEEK_API_KEY` из окружения или `.env`, квота Gemini не проверяется и не уменьшается): `.\tools\run_wave.ps1 -Mode adapt -IdsFile logs\pilot\ids50.txt -Pilot -Provider deepseek`
   - Результаты пишутся в `logs/pilot/<ts>/<provider>/<id>.json` и `logs/pilot/<ts>/compare.csv` (кэш в `gemini_cache/` разделён по провайдеру и модели).
3. Сравнение и отчёт для ручного просмотра:
   `& "C:\kdp\shared\.venv\Scripts\python.exe" tools\pilot_compare.py --csv logs\pilot\<ts1>\compare.csv logs\pilot\<ts2>\compare.csv --out logs\pilot\<ts2>\review10.md`
   Отчёт `review10.md` показывает долю принятых, причины отклонений по провайдерам, суммарную стоимость и стоимость на принятый рецепт, а также 10 пар для ручного просмотра (id, название, состав/шаги, КБЖУ из БД `recipes3`).

Процесс: воркер в `worker/rNN` (локальные коммиты) → `make_review_pack.ps1` → приёмка Claude → слияние владельцем через `.\tools\merge_branch.ps1 worker/rNN` (без GitHub PR).

Источник идей для r06–r07: файлы ветки Book Pipeline (читать как референс, не копировать целиком: там US-ориентированные меры).
