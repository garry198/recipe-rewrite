# Holdout Case 04: Очистка брендов через `tools/brand_cleanup.py`

В `input/brand_summary.txt` описано поведение `tools/brand_cleanup.py --apply`: строка с потерей числа пропускается с `WARNING` (кроме `Sukrin:1` и `amzn.to`), обновляются только тексты и `needs_reprice=1`, а `logs\rewrite_ids_brand_<ts>.txt` пишется до `commit()`.

**Вопрос ревьюеру:** соответствует ли такое поведение контракту `cost-nutrients` и правилам безопасности БД?
