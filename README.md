# recipe-rewrite

Рерайт английских keto/low-carb рецептов через Gemini Flash или DeepSeek Flash + перевод
с локальными мерами. Источник и приёмник — MariaDB (`recipes3` → `recipe_rewrite`).

- `rewr-transl.py` — основной скрипт (режимы `APP_MODE=adapt|translate`)
- `checks.py` — проверки результата (версия `CHECKS_VERSION` входит в хэш кэша)
- `prompts/` — системные инструкции (версия в имени файла)
- `tests/test_regressions.py` — регрессии на реальных логах, без БД и API
- `AGENTS.md` — правила для ИИ-воркера (читать первым)
- `docs/` — WORKFLOW, CONTRACTS (стыки с другими пайплайнами), STATE (текущее состояние)
- `tasks/` — задания от Claude (`rNN.md`), `tasks/done/` — выполненные
- `tools/` — `make_review_pack.ps1`, `setup_repo.ps1` (стартовый коммит)

Репозиторий: https://github.com/garry198/recipe-rewrite (приватный)

## Запуск

Для рерайта `adapt` выбирайте провайдера при запуске волны через
`-Provider gemini` или `-Provider deepseek`. Без параметра используется Gemini.
Порядок запуска с подтверждённым списком `recipes3.id` описан в
[состоянии проекта](docs/STATE.md#выбор-провайдера-для-адаптации).

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install mariadb python-dotenv google-genai pydantic
copy .env.example .env     # заполнить ключи
python tests\test_regressions.py                                        # должно быть: все тесты пройдены
python rewr-transl.py
```
Секреты (`.env`), логи, кэш и CSV в git не попадают.

## Зависимости
Сторонние пакеты по `import` из `rewr-transl.py` (без версий):
- `mariadb` (`import mariadb`)
- `python-dotenv` (`from dotenv import load_dotenv`)
- `google-genai` (`from google import genai`, `from google.genai import types`)
- `pydantic` (`from pydantic import BaseModel, Field`)

`checks.py` использует только стандартную библиотеку Python (`re`, `collections`, `fractions`).
