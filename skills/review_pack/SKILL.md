# Навык: Сдача пакета ревью (`recipe-rewrite`)

## Порядок сдачи
1. Запустить `.\tools\make_review_pack.ps1 rNN`.
2. Папки из `.gitignore` (`backups/`, `reviews/*`) создавать вручную через `New-Item -ItemType Directory -Force`, если отсутствуют.
3. Заполнить `reviews\rNN\worker_notes.md` по шаблону из `make_review_pack.ps1` (кратко, только итог, без пересказа diff и процесса): «Что изменено», «Версии», «Тесты», «Проверка на эталоне (было/стало)», «Запись в БД», «Что не сделано / отклонения», «Вопросы к Claude», «Как проверить».
4. Итоговые файлы в `reviews\rNN\`: `diff.patch`, `tests.txt`, `worker_notes.md`, `stat.txt`, `commits.txt`, `compile.txt`.
5. При конфликтах слияния (в т.ч. при `git merge main` в `worker/rNN`) не разрешать молча — сохранить разрешение в `reviews/rNN/merge_resolution.patch` (`git diff` после разрешения) и описать в `worker_notes.md`.
6. Правки документации (`CLAUDE.md`, `GEMINI.md`, `AGENTS.md`, `docs/*`) коммитить сразу; ждать приёмки Claude, не брать следующее задание самовольно.
7. Если приёмка требует правок, дополнять ту же ветку `worker/rNN` подзадачами `rNN.1`, `rNN.2`… и пересобирать пакет.
