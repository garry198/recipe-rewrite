# AGENTS.md — правила перенесены

Актуальные правила проекта: [CLAUDE.md](CLAUDE.md) / [GEMINI.md](GEMINI.md) и [skills/review_pack/SKILL.md](skills/review_pack/SKILL.md).
Общие стандарты всех проектов: `C:\kdp\_hub\AGENT_STANDARDS.md` (прочитать первым).
## Доска и планы чата (co38, обязательно)
1. Написал задачу `tasks\<чат>\<код>.md` → у неё есть карточка в статусе `todo` (`python tools\board.py sync-cards --skip-accepted --create`).
2. Начал выполнять → карточка `in_progress`; её ставит `start_task.ps1` сам, руками статус не менять.
3. Закрыл (`accept`) → карточка `done`; это делает `accept.ps1` сам.
4. В конце каждой сессии/задачи обнови `plans\<чат>.md` в `_hub`: 5–10 строк «делаю сейчас / дальше / жду кого или чего». Это обязательный последний пункт задачи перед коммитом.
5. Задачи наперёд (придуманы, но не начаты) — резерв `<префикс>-p<N>` в `tasks\<чат>\plan\` с полями `parent`, `order`, `depends_on`, `ready`, `created`; карточка `planned`. Запуск — `python tools\board.py promote-plan <резерв> <новый-код>`, отмена — `python tools\board.py drop-plan <резерв> --why "..."`.
6. Первым шагом работы (до чтения старой почты и до начала кода) выполни `python tools\board.py status --chat <я>` в `_hub` и прочитай результат; после этого читай только новые письма.
Имя `<чат>` — папка чата в `inbox` (`cost`, `rewrite`, `ingest`, `images`, `book`, `paperback`, `co`, `mv`, `planner`); шаблоны лежат в `_hub\plans\`.