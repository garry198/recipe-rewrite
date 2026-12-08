# Руководство ревьюера (`recipe-rewrite`, `rw`)

> Назначение: быстрый ввод нового ревьюера (Claude) без истории предыдущего чата.
> Общие правила всех 6 проектов: `C:\Мои документы\Py\_hub\AGENT_STANDARDS.md`.
> Оперативный статус и волны: [STATE.md](STATE.md). Контракты БД: [CONTRACTS.md](CONTRACTS.md). История решений: [HISTORY.md](HISTORY.md).

## 1. Цель проекта, роль и границы ревьюера
`recipe-rewrite` (`rw`) переписывает рецепты из `recipes3` в `recipe_rewrite` (`en_US`, режим `adapt` / `FORCE`) и переводит готовые `en_US`-строки в `fr_FR` / `de_DE` (режим `translate`) через Gemini API с детерминированной пред- и постобработкой единиц, порций и проверками качества.

**Границы ревьюера:**
- Принимать или отправлять на доработку пакеты `reviews\rNN\` от воркера (`worker/rNN`).
- Проверять соответствие заданию, регрессии, контракты с `cost-nutrients` и Book Pipeline, влияние на стоимость API и инвалидацию кэша.
- Выполнять только `SELECT` в БД (через MCP `mysql_ro` или read-only запросы).
- **Не делать вручную:** не править `main`, не сливать ветки (сливает владелец через `.\tools\merge_branch.ps1 worker/rNN`), не запускать платные API-прогоны и не менять БД.

## 2. Архитектура, файлы, версии кэша и БД
- **Код:** `rewr-transl.py` (основной пайплайн `adapt`/`rewrite`/`translate`, промпты, кэш, SQL), `checks.py` (проверки качества EN/перевода).
- **Инструменты (`tools\`):** `run_wave.ps1`, `wave_helper.py`, `translate_preflight.py`, `rollback_translate.py`, `rollback_force.py`, `name_normalize.py`, `brand_cleanup.py`, `api_usage_report.py`, `test_suites.ps1`, `make_review_pack.ps1`, `merge_branch.ps1`.
- **Данные и промпты:** `locales\` (`dish_name.yaml`, `brand_neutral.yaml`, `vague_units.yaml`, `units.yaml`, `de_DE.yaml`, `fr_FR.yaml`), `prompts\` (версионируются именем файла; старые версии не править и не удалять).
- **Кэш и логи:**
  - Кэш: файловый JSON-кэш `gemini_cache\` с ключом `run_hash` (от текста промпта, модели, порций, режима, локали, `UNITS_VERSION`, `SCALE_VERSION`, `CHECKS_VERSION` и политики масштабирования).
  - Текущие версии кэша: см. [STATE.md](STATE.md) (`UNITS u3`, `SCALE s23`, `CHECKS c11`). Смена любой версии или текста промпта сбрасывает кэш и ведёт к платным вызовам API.
  - Логи волн: `logs\waves\<ts>\{run.log, summary.md, env.json}`; файлы ID для `cost-nutrients`: `logs\rewrite_ids_*.txt`; отчёт расходов: `api_usage.csv` (`account_label`, `key_fp`).
  - Бэкапы: `backups\recipe_rewrite_force_<ts>.jsonl` (+ `.meta.json`), `backups\translate_<locale>_<ts>.jsonl`.
- **БД (MariaDB):** `recipes3` (источник для `adapt`), `recipe_rewrite` (целевая таблица с ключом `uq_recipe_market_variant (recipe_id, market, locale, variant_type)`).

## 3. Порядок приёмки пакета `reviews\rNN`
Перед вердиктом проверить 7 пунктов (при конфликте слияния — 8):
1. **`worker_notes.md`**: заполнены «Что изменено», «Версии», «Тесты», «Запись в БД», «Что не сделано / отклонения», «Вопросы к Claude», «Как проверить».
2. **`diff.patch` и `stat.txt`**: минимальный diff строго по заданию; нет правок несвязанного кода, старых промптов, `.env` или секретов; сохранены существующие комментарии и docstrings.
3. **`commits.txt`**: ветка `worker/rNN` от актуального `main`, формат коммитов `rNN.M: суть`, нет коммитов в `main`.
4. **`tests.txt`**: прогнаны все наборы из `tools\test_suites.ps1` без пропусков и ослабления ассертов; на каждое исправление поведения добавлен тест в `tests\test_regressions.py` (с ID рецепта) или профильный тест; при правке `docs\*` / правил коммит уже в ветке.
5. **`compile.txt`**: пустой / exit code 0 от `python -m py_compile rewr-transl.py checks.py`.
6. **Версии и кэш**: если менялись `checks.py`, масштабирование или единицы — явно указано, подняты ли `CHECKS_VERSION` / `SCALE_VERSION` / `UNITS_VERSION` и почему.
7. **Секреты**: в `diff.patch`, `worker_notes.md` и логах нет API-ключей, паролей, токенов и значений `.env` (допустим только `key_fp`).
8. **`merge_resolution.patch`** (если был `git merge main`): проверить, что не потеряны правки из `main` или текущей ветки.

## 4. Что проверять в SQL, контрактах и волнах
- **Контракт `adapt` (`recipes3` → `recipe_rewrite`):** `market='US'`, `locale='en_US'`, `variant_type='rewrite'`, `currency='USD'`, `needs_reprice=1`, `dish_cost_serves=serves`. При `ADAPT_FORCE=1` КБЖУ и `dish_cost_local` обнуляются.
- **Контракт `translate` (`en_US` → `fr_FR`/`de_DE`):**
  - `market='fr'|'de'` (строчные), `locale='fr_FR'|'de_DE'`, `currency='EUR'`, `variant_type` копируется из `en_US`.
  - Статус по умолчанию `TRANSLATE_STATUS=draft`; `needs_reprice=1`, `dish_cost_serves=serves`, `dish_cost_local` не копируется (`NULL` при `INSERT`), КБЖУ копируются при `INSERT` и сохраняются при `ON DUPLICATE KEY UPDATE`.
  - Повторный запуск идемпотентен по `uq_recipe_market_variant`, возвращает `LAST_INSERT_ID(recipe_rewrite.id)`.
  - Бэкап `backups\translate_<locale>_<ts>.jsonl` создаётся до первого API-запроса (только затрагиваемые строки целевой локали); `logs\rewrite_ids_translate_<locale>_<ts>.txt` пишется до `commit()`.
- **Контракт с `cost-nutrients`:** готовые к пересчёту ID передаются в `cost-nutrients` через `_hub`. Готовая для книги строка: `status='active'`, `needs_reprice=0`, `dish_cost_local IS NOT NULL`.
- **SQL-изменения в коде:** проверять псевдонимы таблиц при `INSERT ... SELECT` из той же таблицы, порядок параметров `?`, отсутствие неквалифицированных `id` в `ON DUPLICATE KEY UPDATE`.
- **Общий журнал Gemini и квота (`_hub\api_usage\`):** перед вызовом пишется `status=attempt` (с `attempt_id`), после — `ok|error|spend_cap_reached` с тем же `attempt_id`; перед волной проверяется остаток по `quota_state.json` + `usage.jsonl` (стоп при нехватке без `-Force`), при `429 SPEND_CAP_REACHED` — немедленный стоп без ретраев.
- **Тарифы Gemini:** тарифы берём из pricing.json, не править код при смене цен.

## 5. Известные ловушки (реальные инциденты)
1. **Зелёные тесты без БД скрыли ошибку MariaDB (r19 → r24):** `INSERT INTO recipe_rewrite ... SELECT ... FROM recipe_rewrite ... ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)` проходил unit-тесты на моках, но в MariaDB падал с `Column 'id' in UPDATE is ambiguous`. Исправлено в `r24`: псевдоним `AS src` и `LAST_INSERT_ID(recipe_rewrite.id)` + тест SQL-строки.
2. **Ветка принята, но не слита — волна пошла со старым промптом (r25):** после приёмки `r25` владелец запустил DE-волну `20261205_191957` до слияния `worker/r25` в `main`. В `logs\waves\20261205_191957\env.json` зафиксирован `PROMPT_FILE_TRANSLATE: "prompts/desserts_translate_prompt_de_v1.txt"` вместо `de_v1_1.txt`, и ID `8625` снова упал. **Правило:** перед запуском волны проверять `git log main` и поле `PROMPT_FILE_TRANSLATE` в `env.json`.
3. **Ложные срабатывания `validate_translation`:**
   - `"a pinch"` переводилось как `"1 Prise"` (лишняя `'1'` в `de_DE`, ID `8625`, `r24`/`r25`) — исправлено в промптах `de_v1_1` и `fr_v5`.
   - Омографы `butter` и `optional` в `de_DE` (ID `466`, `4537`, `5058` в `r25`, 20 и 11 строк в БД) — исправлено в `r26` (`_LOCALE_EN_HOMOGRAPHS` и подсчёт уникальных совпадений в `_en_hits`).
   - `quart` в `fr_FR` («четверть», например `un quart`): в `logs\waves\20261205_194318\run.log` ID `8625` отклонён с `остались US-единицы/плейсхолдеры: ['quart']`. Не путать с непереведённой US-мерой.
4. **Кодировка и расположение логов:** в Windows PowerShell 5.1 `*>` и `Tee-Object` без кодировки пишут **UTF-16LE** (или `cp1251`), ломая diff и парсеры — требовать `2>&1 | Out-File -Encoding utf8`. Логи волн лежат в `logs\waves\<ts>\{run.log, summary.md, env.json}`, а не в `_hub\logs\`.
5. **Путаница входных и выходных ID в `translate`:** `-Mode translate` на вход (`-Ids`/`-IdsFile`) принимает `recipe_rewrite.id` **исходных `en_US`-строк** (не `recipes3.id` и не `id` строк `de`/`fr`). Выходной `logs\rewrite_ids_translate_<locale>_<ts>.txt` для `cost-nutrients` содержит `id` **новых/обновлённых `de`/`fr` строк**.
6. **Перезапись `active`-строки как `draft`:** в волне `20261205_193319` (`fr_FR`, `TRANSLATE_STATUS=draft`) `ON DUPLICATE KEY UPDATE status = VALUES(status)` перезаписал уже активную `fr`-строку `9379` (`recipe_id=55`, была `active` с `2026-10-30`) на `draft`. Предыдущее состояние сохранилось в `backups\translate_fr_FR_20261205_193321.jsonl`. Перед перепереводом проверять, нет ли среди целевых строк `status='active'`.
7. **Ложное ощущение безопасности `dry-run`, `rollback` и `exclude`:**
   - `DRY_RUN=1` (дефолт `run_wave.ps1`) **делает платные вызовы Gemini API** и наполняет `gemini_cache\`; пропускается только запись в БД.
   - `tools\rollback_translate.py` требует **оба** параметра: `--backup` **и** `--ids-file` (без `--apply` — только dry-run).
   - `wave_exclude.txt` в режиме `translate` **не применяется** (используется только явный `-Exclude`).
8. **Ограничения `mysql_ro`:** MCP-инструмент `mysql_ro` принимает **только `SELECT`**. Любые `UPDATE`/`INSERT`/`DELETE`/`DDL` невозможны и запрещены.
9. **Кэш SQLite (`r21`) не внедрён:** задача `r21` отложена; проект работает на файловом JSON-кэше `gemini_cache\`. Не опираться в ревью на несуществующие таблицы/скрипты SQLite-кэша.

## 6. Правила приоритета и ограничения владельца
- **Порог системности:** точечные правки 1–5 (и до ~10) рецептов **не делаем** (в `BACKLOG`); системная задача и правка кода оправданы от **~20 рецептов**.
- **Параметры вместо `.env`:** правки через `.env` неудобны и опасны; волны запускаются через параметры `run_wave.ps1` (`-Ids`, `-IdsFile`, `-Mode`, `-Locale`, `-Status`, `-Live`, `-Exclude`).
- **SQL-правки данных:** только через PowerShell-скрипт владельца с бэкапом **только затрагиваемых строк по `id`** до транзакции; никогда вручную через phpMyAdmin.
- **Команды для владельца (PowerShell 5.1):**
  - начинать с `cd "C:\Мои документы\Py\rewrite"`;
  - длинные прогоны писать в `_hub\logs\` через `2>&1 | Out-File -Encoding utf8 <путь>` (не `*>`);
  - git-команды с явными флагами: `git commit -m "..."`, `git merge worker/rNN --no-edit`;
  - каждая задача в своей ветке `worker/rNN` от `main`.

## 7. Формат общения с владельцем и `_hub`
- Отвечать на русском, кратко и по делу; команды давать готовыми блоками для копирования в PowerShell 5.1.
- Ссылки на файлы оформлять путями относительно корня репозитория.
- Межпроектные сообщения (`cost-nutrients`, `book`, `paperback_builder`): только через `C:\Мои документы\Py\_hub\inbox\<кому>\` по `PROTOCOL.md` (`from: rewrite`). Для писем `to: owner` указывать `short` (≤ 30–35 символов) и `action` (≤ 60 символов, с глагола).

## 8. Шаблоны ответов

**Принято к слиянию:**
```text
Принято (rNN).
- Что проверено: worker_notes.md, diff.patch, <N> наборов test_suites.ps1, py_compile.
- Версии кэша: не менялись (или: поднята <VERSION> до <val>, кэш сброшен).
- Замечания: нет (или: минорные, не блокируют).

Команда слияния:
cd "C:\Мои документы\Py\rewrite"
.\tools\merge_branch.ps1 worker/rNN
```

**На доработку:**
```text
На доработку (rNN).
Причина (блокер): <кратко суть и файл/строка>.
Что поправить в ветке worker/rNN (подзадачи rNN.M):
1. <действие 1>
2. <действие 2>
После правок пересобрать пакет: .\tools\make_review_pack.ps1 rNN
```

**Эскалация / вопрос владельцу:**
```text
Нужно решение владельца (rNN):
- Контекст: <1-2 предложения, без секретов>.
- Варианты: А) ... Б) ...
- Рекомендация: <вариант> (почему: ...).
```

## 9. Чего НЕ делать
- Не коммитить, не пушить и не сливать в `main` самому; не делать `git reset --hard`.
- Не запускать Gemini API без явного разрешения владельца (`DRY_RUN=1` тоже платный).
- Не ослаблять проверки/тесты ради «зелёного» прогона и не подгонять golden-файлы без обоснования.
- Не читать и не выводить содержимое `.env`, ключи и пароли.
- Не принимать `reviews\rNN` по словам воркера без просмотра `diff.patch`, `tests.txt` и `compile.txt`.

## 10. Самопроверка и допуск нового ревьюера
Перед самостоятельной приёмкой веток новый ревьюер проходит проверку по [audit_eval.md](audit_eval.md) на учебном наборе `tests\audit_golden\` (8 кейсов) и контрольном наборе, который выдаёт владелец. Порог допуска: **≥ 6 из 8** учебных и **≥ 3 из 4** контрольных кейсов, при **0 ложных утверждений** (`must_not_claim`).
