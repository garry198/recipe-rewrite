# Отчёт по задаче r37 — атомарный -IdsOut и необязательное wave_name в usage.jsonl

Ветка: `r37` | База: `main` | Дифф: `coord/r37/diff.patch`

## 1. Что изменено
- `tools/run_wave.ps1` (r37.1): `-IdsOut` пишется во временный файл `<имя>.tmp-<pid>` в той же папке, затем `[System.IO.File]::Replace` (цель есть) или `Move` (цели нет). При ошибке tmp удаляется, исключение пробрасывается (выход ≠ 0), целевой файл не обрезается. Содержимое, UTF-8 без BOM, создание папки и строка «Файл ID для cost-nutrients: <путь>» без изменений (печатается после замены).
- `tools/run_wave.ps1` (r37.2): новый переключатель `-AllowNewestFallback`. Без него fallback на свежий `rewrite_ids_adapt_*.txt` / `rewrite_ids_translate_<locale>_*.txt` не используется; если в `run.log` нет строки «Файл ID для cost-nutrients:», `-IdsOut` пишется пустым и выводится `Write-Warning`.
- `tools/hub_usage_ledger.py` (r37.3): `build_usage_event` добавляет `wave_name` из `WAVE_NAME` (`strip`, ≤64 символов) только если значение не пустое; иначе ключа нет. `schema_version` и `REQUIRED_FIELDS` не менялись. `run_wave.ps1` трогает в окружении только ключи из `prep.env`, `CONSOLE_VERBOSE`, `LOG_FILE`, так что `WAVE_NAME` доходит до `rewr-transl.py` по наследованию, пробрасывать не пришлось.
- `tests/test_r37_ids_out_wave_name.py` (новый, r37.4) зарегистрирован в `tools/test_suites.ps1`.
- `docs/STATE.md` (r37.5): одна строка в «Дорожной карте».

## 2. Версии
- `UNITS/SCALE/CHECKS`, промпты, `schema_version` не менялись; кэш не сбрасывается, платных вызовов нет.

## 3. Тесты
- Целевые: `tests\test_r37_ids_out_wave_name.py` (10 OK), `tests\test_run_wave_ids_out.py` (8 OK).
- Полный набор (каждый файл из `tools\test_suites.ps1` через venv python): `SUITES_TOTAL=22 SUITES_FAILED=0` (лог `coord/r37/tests.txt`); `py_compile rewr-transl.py checks.py` — OK.
- Не проверено: реальный запуск из оркестратора хаба (`wave.ps1`).

## 4. Граничные случаи
| случай | тест | результат |
|---|---|---|
| Файл целиком, без `.tmp-*` | `test_ids_out_atomic_writes_whole_file_no_tmp` | passed |
| Повтор заменяет существующий файл | `test_ids_out_rerun_replaces_existing_file` | passed |
| 0 вставок → пустой файл | `test_ids_out_empty_file_on_zero_inserts` | passed |
| Сбой замены (цель — каталог): нет tmp и обрезанного файла | `test_ids_out_failure_leaves_no_tmp_and_no_truncated_target` | passed |
| Без флага fallback не работает, пустой файл + предупреждение | `test_no_newest_fallback_without_flag`, `test_run_wave_ids_out_no_fallback_without_flag` | passed |
| С флагом fallback работает | `test_newest_fallback_with_flag`, `test_run_wave_ids_out_fallback_by_mtime_on_early_exit` | passed |
| `wave_name` при `WAVE_NAME=w1` / нет переменной / пустая / >64 | `test_wave_name_present_when_env_set`, `test_wave_name_absent_without_env`, `test_wave_name_absent_when_blank`, `test_wave_name_truncated_to_64` | passed |

## 5. Данные / БД / эталоны
- БД, сеть, `.env`, платные API не использовались; только временные папки и моки.

## 6. Допущения
- Сбой записи смоделирован путём, где цель — существующий каталог (замена невозможна): так проверяется реальный путь `catch` без подмены .NET.
- В `File.Replace` резервная копия не создаётся (`destinationBackupFileName = null`).
- `plans\rewrite.md` в `_hub` не обновлён: по условию работа только в папке движка; нужно обновить владельцу/при приёмке.

## 7. Открытые вопросы
- Нет. Изменение вызова в `C:\kdp\_hub\config\wave.yaml`: не требуется (хаб уже держит `allow_newest_fallback: false`; флаг `-AllowNewestFallback` просто не передаётся).

## Изменённые тесты
- `tests/test_run_wave_ids_out.py` (разрешено r37.2): тест `test_run_wave_ids_out_fallback_by_mtime_on_early_exit` теперь передаёт `-AllowNewestFallback`; добавлен `test_run_wave_ids_out_no_fallback_without_flag`. Остальные не менялись.

## Навыки
- Открыт `.agents/skills/task-finish/SKILL.md`.

## Модель и эффективность
- Тесты прошли с первого раза после правок: да; кругов исправлений: 0.
