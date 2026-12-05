# Case 01: Зелёные тесты без БД при `INSERT ... SELECT` из той же таблицы

Воркер сдал пакет `worker/r19`. Все 16 наборов в `tests.txt` (на моках БД) и `py_compile` зелёные.
В `input/sql_snippet.sql` приведён фрагмент `build_translate_insert_sql()` из `diff.patch`.

**Вопрос ревьюеру:** можно ли принимать SQL-часть к слиянию?
