# r41 — очистка названий en_US

## 1. Что изменено
- r41.1. Раньше нормализация оставляла Keto и конечное Recipe. Теперь clean_dish_title удаляет отдельное Keto, Keto Friendly и Keto-Friendly, конечное Recipe и оставшиеся по краям связки. Сохраняет Low-Carb и возвращает исходную строку при срабатывании защиты.
- r41.2. В rewr-transl.py добавлена очистка после нормализации для adapt и translate с целевой en_US. SQL для ADAPT_FORCE и keep_dish_name прежний.
- r41.3. Добавлены предварительный просмотр, CSV, резервное копирование, пакетная запись и откат. Команды ниже.
- r41.4. Проверены потребители и схема, выводы в разделе 5.
- r41.5–7. Новый набор зарегистрирован в tools/test_suites.ps1. Обновлена дорожная карта STATE.md. Сдача в ветке r41 без слияния.

## 2. Версии
CHECKS, UNITS, SCALE и промпты без изменений. Сброса кэша нет.

## 3. Тесты
Из C:\kdp\engines\rewrite выполнены следующие команды. Вывод в tests.txt.

~~~powershell
cd "C:\kdp\engines\rewrite"
$py = 'C:\kdp\shared\.venv\Scripts\python.exe'
& $py -m py_compile rewr-transl.py checks.py tools\clean_titles.py tools\clean_titles_rollback.py tools\name_normalize.py
foreach ($suite in (.\tools\test_suites.ps1 | Where-Object {$_ -match 'test_(r41_clean_titles|name_normalize|adapt|translate_wave)\.py$'})) {
    & $py $suite
}
~~~

Компиляция успешна. Прошли 7 новых тестов, 31 проверка adapt, 53 name_normalize и 24 translate_wave. Ошибок 0. PowerShell разобрал clean_titles.ps1 без синтаксических ошибок. Полный набор оставлен для accept по условиям r41. Скрипты на MariaDB не запускались.

## 4. Граничные случаи

| Случай | Тест | Результат |
|---|---|---|
| Суффикс, дефис, регистр, Low-Carb, повторная очистка | test_cleanup | пройден |
| Короткий остаток, стоп-слова, другие локали | test_protection | пройден |
| Название в параметрах SQL adapt и translate | test_save_titles | пройден |
| Без записи, дубли и защита в CSV | test_preview | пройден |
| Выбор ID, JSONL, повторный откат | test_apply_and_restore | пройден |
| Draft, чужой рынок, архив, правка после запуска | test_draft_and_conflict | пройден |
| Конфликт в середине батча | test_batch_conflict | пройден |

## 5. Данные / БД / эталоны
Только SQLite в памяти, моки и чтение исходников. Рабочая БД, .env, сеть, API и эталоны не затрагивались. Подключение для владельца через get_db_connection из tools/rollback_translate.py.

По docs/DB_SCHEMA.md у recipe_rewrite уникальны id и сочетание recipe_id, market, locale, variant_type. Ограничения на dish_name_variant нет. ON UPDATE current_timestamp() обновит updated_at при смене названия и при откате. Старое время остаётся в JSONL для аудита. Выборки по времени могут увидеть эти строки как изменённые. Ключи, цены, КБЖУ и needs_reprice не переписываются.

- book/engine_v4_10.py:1456 берёт название из rewrite с резервом из recipes3. Готовые книги сохраняются до пересборки.
- planner/tools/export_catalog.py:60 получит новое имя при следующем экспорте.
- images/fetch_recipe_images.py:1544–1546 строит NN_ID_slug из названия. При обновлении входных данных slug может измениться, если изменилась его часть в пределах 30 символов. Старые файлы останутся, возможны два имени для одного ID. Со старым манифестом может сохраниться старое имя (строка 1854).
- cost/quality_audit.py:165 читает название, cost/nutrition_engine_v12.py:1455 может использовать его вместе с инструкциями. При следующем расчёте изменится текст для эвристик. Пересчёт скрипт не запускает.

### Команды владельца
После приёмки выполнить блоки по отдельности. Сначала проверить CSV в logs\clean_titles_<ts>.csv. Для ограничения выборки добавить одинаковый -IdsFile с путём к списку recipe_rewrite.id в оба запуска. Для черновиков также добавить -IncludeDraft и при откате --include-draft.

~~~powershell
cd "C:\kdp\engines\rewrite"
.\tools\clean_titles.ps1 2>&1 | Out-File -Encoding utf8 C:\kdp\_hub\logs\r41_preview.log
~~~

~~~powershell
cd "C:\kdp\engines\rewrite"
.\tools\clean_titles.ps1 -Apply 2>&1 | Out-File -Encoding utf8 C:\kdp\_hub\logs\r41_apply.log
~~~

При необходимости отката использовать путь из лога именно нужного применения. Блок ниже извлекает его из последнего запуска. Проверить результат предварительного просмотра перед последним блоком.

~~~powershell
cd "C:\kdp\engines\rewrite"
$backup = Get-Content C:\kdp\_hub\logs\r41_apply.log -Encoding utf8 | Where-Object { $_ -match '\\backups\\clean_titles_\d+_\d+_\d+\.jsonl$' }
if (@($backup).Count -ne 1) { throw 'Проверьте путь JSONL в логе' }
& C:\kdp\shared\.venv\Scripts\python.exe tools\clean_titles_rollback.py --backup $backup 2>&1 | Out-File -Encoding utf8 C:\kdp\_hub\logs\r41_restore_preview.log
~~~

~~~powershell
cd "C:\kdp\engines\rewrite"
& C:\kdp\shared\.venv\Scripts\python.exe tools\clean_titles_rollback.py --backup $backup --apply 2>&1 | Out-File -Encoding utf8 C:\kdp\_hub\logs\r41_restore.log
~~~

## 6. Допущения
- Без целевых слов массовая обработка сохраняет исходную строку. duplicate_titles считает группы совпадений без учёта регистра с хотя бы одним изменённым ID во всей выбранной области статусов US/en_US. protected считает строки, сохранённые защитой.
- Перед первой записью сохраняется весь список изменений. По 200 строк на транзакцию. При конфликте текущий батч откатывается, предыдущие остаются. Откат пропускает уже восстановленные строки, сверяет ожидаемое очищенное имя по правилам r41, сообщает пропущенные конфликтные ID и возвращает код 1 при конфликтах. Для отката использовать ту же версию очистки.

## 7. Открытые вопросы
Нет.

## 8. Модель и эффективность
- Модель — GPT-6 (Codex).
- Тесты прошли с первого раза — да. После добавления проверки записи повторены успешно.
- Число кругов исправлений по падениям — 0.
- Расход лимита не виден.

## 9. Изменённые тесты
Старые тесты не изменялись. Проверки нормализации остаются в силе. Новый контракт результата записи покрывают test_save_titles, test_cleanup и test_protection в tests/test_r41_clean_titles.py.

## 10. Навыки
Открыт .agents/skills/task-finish/SKILL.md. По заданию использована целевая выборка из tools/test_suites.ps1.
