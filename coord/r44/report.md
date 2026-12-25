# r44 — тарифы v2
## Карта влияния до правок
|Место|Что делает|Что заменить|
|---|---|---|
|tools/hub_usage_ledger.py load_pricing_config, get_model_pricing, get_deepseek_pricing|v1, default и локальные ставки|load_pricing и select_rate|
|estimate_prompt_cost_usd, estimate_wave_cost_usd|оценки попытки и волны|текущий тариф, неизвестная цена без default|
|build_usage_event|принимает готовую сумму|price_event по timestamp, сохранить оценку attempt|
|rewr-transl.py SessionTracker|расход Gemini и DeepSeek, CSV и пилот|единый момент и цена с событием|
|check_wave_quota, _generate, MAX_RUN_COST_USD|квота до волны, накопленный расход до батча|проверка тарифа до API, лимит по актуальным суммам|
|append_usage_event|os.write в usage.jsonl|append_jsonl_locked|
|calculate_remaining_quota_usd|quota_state.json и журнал только читает|без изменений|
|wave_helper, run_wave, translate_preflight, api_usage_report, pilot_helper, pilot_compare|передают лимит, проверяют данные или используют готовые суммы|без изменений|
