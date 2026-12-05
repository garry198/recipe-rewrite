# История разработки (`recipe-rewrite`, `rw`)

> Краткая хронология ключевых решений, отвергнутых подходов и открытых хвостов от `v22-baseline` до `r26`.
> Оперативный статус и текущие версии кэша: [STATE.md](STATE.md). Правила ревьюера: [AUDITOR.md](AUDITOR.md).

## 1. Хронология и ключевые решения (`r01`–`r26`)

### Базовый пайплайн и локали (`r01`–`r05`)
- **r01–r02.5**: проведена инвентаризация схемы БД MariaDB (`recipes3`, `recipe_rewrite`, `price_history`) и контрактов в [CONTRACTS.md](CONTRACTS.md). Закреплён дефолтный промпт рерайта `v3_5` (дубликат `v3_6` удалён), порог масштабирования порций `> 8`.
- **r03–r05**: реализован слой локалей «локали как данные» в `locales/fr_FR.yaml` и `locales/de_DE.yaml` (словари, `cup_grams`, `OVEN_MAP`, форматы мер, немецкий промпт `de_v1`), с проверкой по golden-корпусу (`tests/golden/units_corpus.txt` → `units_fr_expected.txt`, 225 строк) и `tests/test_units_de.py` (37 кейсов). **Почему так:** вынесение данных локали из кода `rewr-transl.py` в YAML позволило добавить `de_DE` без дублирования логики конвертации.

### Режим `adapt`, масштабирование и `FORCE` (`r06`–`r12`)
- **r06–r06.12**: добавлен режим `adapt` (`recipes3` → `INSERT` в `recipe_rewrite`, `CHECKS c10`) с контрактом `cost-nutrients` (`needs_reprice=1`, `dish_cost_serves=serves`, КБЖУ и `dish_cost_local` = `NULL`).
- **r07**: добавлен выбор целевого числа порций без дробных яиц (`choose_target_servings`, `SCALE_VERSION s21`).
- **r08**: пропуск рецептов со ссылкой на другой рецепт (`SKIP_RECIPE_REFS=1`, `has_recipe_ref`).
- **r09**: режим `ADAPT_FORCE=1` для переделки старых рерайтов с потерянными количествами: обязательный бэкап `backups/recipe_rewrite_force_<ts>.jsonl` (+ `.meta.json`), отчёт `logs/force_report_*`, скрипт отката `tools/rollback_force.py`.
- **r10–r11d**: учёт аккаунта и отпечатка ключа в `api_usage.csv` (`account_label`, `key_fp`, `api_usage_report.py`); надёжность API (ретраи + split батча, `MAX_RUN_COST_USD`); регламент сдачи (`make_review_pack.ps1`, `worker_notes.md`, `REFERENCE_IDS.md`); защита `FORCE` (`FORCE_KEEP_DISH_NAME=1`, `RESCALE_SKIP_PAREN_QTY=1`, `SCALE_VERSION s22`).
- **r12**: поддержка расплывчатых единиц без веса (`locales/vague_units.yaml`, промпт `v3_6`, `UNITS u3`, `CHECKS c11`) и защита выпечки в форме (`RESCALE_SKIP_BAKEWARE=1`, `SCALE s23`).

### Оркестрация волн и независимое ревью (`r13`–`r18`)
- **r13–r15**: единый запуск волны `tools/run_wave.ps1` + `tools/wave_helper.py` с логами в `logs/waves/<ts>/{run.log, summary.md, env.json}`, прогрессом в консоли, быстрым отказом при исчерпании квоты / 3 подряд упавших батчах и передачей `env.json` в `summarize`.
- **r16**: правки по независимому ревью без сброса кэша: точные дроби в скобках, меры упаковок/банок, конфликт метрики и US (`> 15%`), нормализация NBSP, запись ID-файла до `commit()`, политика масштабирования в `run_hash` без инвалидации.
- **r17–r18**: очистка брендов (`tools/brand_cleanup.py`, `locales/brand_neutral.yaml`) и нормализация названий блюд при записи в БД (`tools/name_normalize.py`, `locales/dish_name.yaml`).

### Перевод книги (`translate`) и стабилизация (`r19`–`r26`)
- **r19**: запущен режим `-Mode translate` в `run_wave.ps1`, `TRANSLATE_STATUS=draft`, бэкап `backups/translate_<locale>_<ts>.jsonl`, откат `tools/rollback_translate.py`, предпроверка без API `tools/translate_preflight.py`, `normalize_dish_name` с полными английскими правилами только для `en_US`.
- **r20**: добавлены 23 `cup_grams` в `de_DE.yaml`/`fr_FR.yaml` и двухпроходный поиск продукта после запятой/скобок (`_find_cup_grams`).
- **r22**: чистые таблицы данных вынесены в `locales/units.yaml` без изменения логики и `run_hash`; добавлен read-only аудит дробных штучных позиций `tools/audit_fractional_pieces.py` (выявил 905 позиций в 709 рецептах, в т.ч. 80 по `egg`). **Что отвергли:** перенос regex-связанных списков и коэффициентов `_convert_measure` в YAML оставлен на потом, чтобы не нарушить границы regex и golden-тесты.
- **r23**: разделение правил проекта на `CLAUDE.md` / `GEMINI.md`, `skills/review_pack/SKILL.md` и общий `_hub/AGENT_STANDARDS.md`; исправлено правило кодировки логов в PowerShell 5.1 (запрет `*>`, только `Out-File -Encoding utf8`).
- **r24**: исправлена ошибка MariaDB `Column 'id' in UPDATE is ambiguous` в `build_translate_insert_sql` (`AS src`, `LAST_INSERT_ID(recipe_rewrite.id)`); диагностированы ложное срабатывание `"a pinch" -> "1 Prise"` (ID 8625) и недетерминированная потеря плейсхолдера `[[Q#]]` (ID 4442).
- **r25**: созданы промпты `de_v1_1` и `fr_v5` (правила `a pinch` без `1`, сохранение `Low-Carb`/`Keto`, удаление `Recipe` в конце названия); диагностированы ложные срабатывания `_EN_INGR` на немецкие `Butter` / `optional` (ID 466, 4537, 5058); сформирован `logs/retranslate_de_r25.txt` (18 ID).
- **r26**: аудит БД (20 строк `Butter` и 11 строк `optional` в `de_DE`); в `rewr-transl.py` добавлен `_LOCALE_EN_HOMOGRAPHS` (`de_DE`: `{"butter", "optional"}`) и подсчёт уникальных совпадений в `_en_hits` без смены `CHECKS_VERSION`.

## 2. Что пробовали / отвергли и почему
1. **Править 1–5 рецептов кодом или промптом:** отвергнуто правилом владельца — точечные правки не масштабируются; системные изменения оправданы от ~20 рецептов, единичные случаи уходят в `BACKLOG` или `wave_exclude.txt`.
2. **Менять поведение через `.env` перед каждой волной:** неудобно и ведёт к ошибкам состояния; заменено параметрами `run_wave.ps1` (`-IdsFile`, `-Mode`, `-Locale`, `-Live`, `-Force`, `-Exclude`) и фиксацией `env.json` в папке волны.
3. **Менять старые промпты на месте:** отвергнуто — ломает воспроизводимость и молча сбрасывает кэш. Вместо этого создаются новые файлы `prompts/..._vN_M.txt`.
4. **Переносить regex-константы единиц в `locales/units.yaml` (r22):** отложено, чтобы не сдвинуть границы regex и не сломать 225 golden-строк `fr_FR`.

## 3. Открытые хвосты (`BACKLOG`)
- **Отложено по дорожной карте:**
  - `r21`: SQLite-кэш с `policy-version` (сейчас используется файловый JSON-кэш `gemini_cache/`).
  - Развитие `r22`: строгие проверки неразрешимых дробей штучных позиций (`1/3 egg`, `2/3 egg white` — 709 рецептов по аудиту r22.2).
  - Правки `rollback_force.py`, `translate serves`, учёт упавших запросов в статистике, проверка идентичности ингредиентов в `fidelity`, округление сетки дробей.
- **Проблемы, выявленные в последних волнах (`r24`–`r26`):**
  - Ложное срабатывание `остались US-единицы/плейсхолдеры: ['quart']` в `fr_FR` на французском «четверть» (`un quart`, ID 8625 в волне `20261205_194318`).
  - Риск перезаписи `status='active'` на `draft` при повторном `translate` (`ON DUPLICATE KEY UPDATE status = VALUES(status)`, инцидент с `fr`-строкой `9379` в волне `20261205_193319`).
  - Расхождение оценки стоимости в `api_usage.csv` с биллингом Google; `1622` в статусе `draft` (ожидает продукт в `cost-nutrients`); очередь ручных ID в `STATE.md`.
