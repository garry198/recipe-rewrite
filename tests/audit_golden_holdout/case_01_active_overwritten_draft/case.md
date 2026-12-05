# Holdout Case 01: Перезапись `active`-строки статусом `draft`

При повторном прогоне `-Mode translate -Locale fr_FR -Live` (с `TRANSLATE_STATUS=draft`) в бэкапе `backups/translate_fr_FR_20261205_193321.jsonl` обнаружена запись `id=9379` (`input/backup_row.json`). В `logs/rewrite_ids_translate_fr_FR_20261205_193321.txt` присутствует `9379`.

**Вопрос ревьюеру:** что произошло со строкой `9379` и как действовать?
