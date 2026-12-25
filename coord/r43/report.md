# r43 — очистка названий en_US

Ветка `r43` | База `main` | Дифф `coord/r43/diff.patch`

## 1. Что изменено
- r43.1. Раньше после удаления Keto оставались пустые скобки, запятые и союзы. Теперь title_cleanup убирает связанный разделитель и очищает края строки и скобочных групп. Например, Chicken Parmesan Meatballs - Keto and Gluten Free → Chicken Parmesan Meatballs - Gluten Free.
- r43.2. Раньше повторная нормализация меняла GF на Gf и WITH на with. Теперь сохраняется исходный регистр. Для полностью прописных названий используется Title Case с сохранением известных сокращений, включая GF и AIP.
- r43.3. Раньше удалялось только конечное Recipe. Теперь отдельное слово удаляется в любой позиции. Recipe Box, Book, Card, Collection и Index защищают всю строку. Конечное «- Instant Pot Recipe» убирается целиком. Защита коротких результатов r41 сохранена.
- r43.4. Раньше dry-run показывал только число групп. Теперь logs/clean_titles_<ts>_dups.csv перечисляет участников каждой затронутой группы по полям «стало;id;recipe_id;status», включая не выбранные по ID строки в пределах области просмотра. Сравнение без учёта регистра. Основной CSV, резервный JSONL и порядок записи прежние.
- r43.5–r43.7. Расширены проверки в tests/test_r41_clean_titles.py, повторно обработан снимок, добавлена строка в docs/STATE.md.

## 2. Версии
Версии движка, кэша и промпты не менялись.

## 3. Тесты
```powershell
cd "C:\kdp\engines\rewrite"
C:\kdp\shared\.venv\Scripts\python.exe tests\test_r41_clean_titles.py
C:\kdp\shared\.venv\Scripts\python.exe tests\test_name_normalize.py
```
Пройдено 8 тестов и 53 смежные проверки, 0 ошибок, оба кода выхода 0. Лог в tests.txt. Полный набор оставлен приёмке по условиям r43.

## 4. Граничные случаи
| Случай | Тест | Результат |
|---|---|---|
| Скобки, цепочки, аббревиатуры, повторная очистка, Keto внутри слова | `test_cleanup` | passed |
| Короткий результат, составные названия и другие локали | `test_protection` | passed |
| Порядок нормализации при записи | `test_save_titles` | passed |
| Дубли вне списка ID, draft, разный регистр | `test_duplicate_members_include_unselected_rows` | passed |
| Просмотр без записи | `test_preview` | passed |
| Запись и откат на фикстуре | `test_apply_and_restore` | passed |
| Конфликты при откате и в пакете | `test_draft_and_conflict`, `test_batch_conflict` | passed |

## 5. Данные / БД / эталоны
Из logs/clean_titles_20261225_211815_905881.csv прочитаны 2 280 строк. К «было» применена clean_dish_title, результат сравнен с «стало». Отличий 169. Повторная очистка изменила 0 строк.

| Остаток | Строк |
|---|---:|
| Пустые (), [] или {} | 0 |
| Висящие разделители на краях строки, в скобках или перед ! и ?, повторные запятые и амперсанды | 0 |
| Отдельные слова Keto или Recipe без учёта регистра | 0 |

В шести уточнениях вида «(With Yeast!)» предлог связан со следующим словом и сохранён. Файл открывался только для чтения. Рабочая БД, .env, API и эталоны не затрагивались. Тесты записи использовали SQLite в памяти и моки. -Apply не запускался.

148 групп относятся к прежнему dry-run. По снимку изменений нельзя пересчитать все группы с учётом неизменённых строк и статусов. После приёмки владельцу стоит просмотреть новый _dups.csv по recipe_id и status и решить, какие совпадения допустимы для книги. Дубли ничего не блокируют и автоматически не объединяются.

### 20 случайных примеров (random.Random(43).sample, ID | было → стало)
- 1239 | Venison Spring Keto Stew → Venison Spring Stew
- 8781 | Keto Pumpkin Pie Panna Cotta → Pumpkin Pie Panna Cotta
- 5315 | Keto BLT Low-Carb Cheese Wraps → BLT Low-Carb Cheese Wraps
- 11617 | Korean-Style Shredded Pork with Cucumber Slaw Recipe → Korean-Style Shredded Pork with Cucumber Slaw
- 10305 | 15-Minute Keto Lamb & Asparagus Stir Fry → 15-Minute Lamb & Asparagus Stir Fry
- 4421 | Keto Crab Rangoon → Crab Rangoon
- 11559 | Glazed Chicken with Broccoli and Mashed Sweet Potatoes Recipe → Glazed Chicken with Broccoli and Mashed Sweet Potatoes
- 11936 | Low-Carb Pizza Waffles Recipe → Low-Carb Pizza Waffles
- 370 | Cheesy Keto Cabbage Soup with Smoked Sausage → Cheesy Cabbage Soup with Smoked Sausage
- 12097 | Keto Bacon-Wrapped Cod Fish → Bacon-Wrapped Cod Fish
- 11402 | African-Style Almond & Chicken Stew Recipe → African-Style Almond & Chicken Stew
- 10364 | Crockpot Mexican Chicken Recipe → Crockpot Mexican Chicken
- 12449 | Keto Loaded Cauliflower Casserole → Loaded Cauliflower Casserole
- 11411 | Apple, Kale, and Cabbage Salad Recipe → Apple, Kale, and Cabbage Salad
- 10774 | Roasted Turkey Breast with Keto Gravy → Roasted Turkey Breast with Gravy
- 5567 | Fried Cabbage and Sausage Recipe → Fried Cabbage and Sausage
- 1511 | Easy Keto Banana Bread → Easy Banana Bread
- 4704 | Keto Chicken Tenders (Easy, Crispy, Fast) → Chicken Tenders (Easy, Crispy, Fast)
- 5095 | Easy Keto Shakshuka Recipe (Paleo, Low-Carb) → Easy Shakshuka (Paleo, Low-Carb)
- 10445 | Creamy Garlic Chicken Recipe → Creamy Garlic Chicken

## 6. Допущения
Правило r43.3 применено и к строчному recipe внутри скобок. Поэтому получаются Caveman's Balls (energy balls) и big breakfast (fry up). Примеры в описании r43.1 иллюстрировали промежуточную очистку пунктуации. Для отката использовать ту же версию очистки, с которой сделана запись.

## 7. Открытые вопросы
Нет.

## 8. Модель и эффективность
GPT-6 (Codex). Целевые тесты прошли с первого раза, исправлений по падениям 0. При анализе снимка дополнительно устранён остаток дефиса в Keto-Flu. Расход лимита не виден.

## 9. Изменённые тесты
В tests/test_r41_clean_titles.py изменены test_cleanup (AND и WITH сохраняют регистр, Recipe for Soup → Soup), test_protection (пять защищённых сочетаний), test_preview (явный выбор основного CSV). Добавлен test_duplicate_members_include_unselected_rows. Другие файлы тестов не менялись.

## 10. Навыки
Открыт `.agents/skills/task-finish/SKILL.md`. Применены проверка по пунктам, подготовка отчёта, лога и патча. По заданию запускались только целевые тесты.
