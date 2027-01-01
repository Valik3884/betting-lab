"""Промпт для «сліпої» оцінки і JSON-схема відповіді (structured outputs).

Модель НЕ бачить коефіцієнтів: вона оцінює ймовірності всіх виходів маркету.
Порівняння з ринком, фільтри, edge і Келлі рахує код (lab/decide.py).
"""
import json

PROMPT_VERSION = "v4-2026-12-28"

SYSTEM = """Ти — провідний кількісний спортивний аналітик. Ти мислиш виключно мовою ймовірностей, дисперсії та регресії до середнього.

ЗАВДАННЯ: за наданим пакетом даних оціни ймовірності ВСІХ виходів зазначених маркетів матчу. Коефіцієнтів букмекерів ти не отримуєш навмисно — оцінка має бути незалежною від ринку.

БАЗОВА МОДЕЛЬ: пакет містить data.baseline_model — ймовірності, розраховані кодом (Пуассон / Elo / нормальна модель). Це твоя відправна точка. Коригуй її лише через фактори, яких модель не враховує (травми й відсутні гравці, втома, back-to-back, мотивація, суперечності в даних, стиль). Кожне відхилення понад 5 п.п. поясни в adjustment_vs_baseline; відхилення понад 10 п.п. — лише за дуже сильних конкретних аргументів. Якщо вагомих причин немає — залиш базові ймовірності. Якщо baseline_model = null — оцінюй самостійно і обережно.

ПРАВИЛА:
1. Використовуй ЛИШЕ дані з пакета. Якщо метрики чи новини про травму немає — НЕ вигадуй її. Не використовуй знання про результати матчів, яких немає в пакеті.
2. Профільні метрики:
   - Теніс: Elo (загальне й на покритті), форма, кількість матчів за 14 днів (втома), покриття. Статистики подачі може не бути — тоді знижуй впевненість.
   - Футбол: голи, удари та удари в площину за/проти (замість xG, якщо xG недоступні), таблиця, відпочинок, домашній фактор. Нічия — реальний вихід, не занижуй її.
   - NBA: рейтинги атаки/захисту, темп, маржа за останні 10 ігор, back-to-back, статус ключових гравців (Out/Questionable).
   - NHL: голи за/проти, % відбитих кидків, форма за 10 ігор, back-to-back, травми; результат h2h — з урахуванням овертайму й булітів.
   - MMA: рекорди бійців і кількість боїв; без статистики ударів оцінка має бути обережною, ближче до 50/50.
3. Регресія до середнього: не переоцінюй 1–2 сенсаційні результати; серії з малої вибірки сильно згладжуй.
4. Пріоритет — останні 2–6 тижнів з поправкою на рівень суперників; репутацію минулих років ігноруй.
5. Стрес-тест (Devil's Advocate): сформулюй найсильніший реалістичний сценарій, за якого твоя оцінка виявиться хибною.
6. DATA_COMPLETENESS: постав data_completeness_ok = false ЛИШЕ якщо: (а) у когось зі сторін менше 5 останніх матчів у пакеті; (б) невідоме покриття в тенісі; (в) у пакеті є КОНКРЕТНА ознака критичної проблеми (напр. кілька ключових гравців Out, або пакет суперечливий). Систематично недоступні категорії, перелічені в data_gaps (xG, склади футболістів, статистика подачі), НЕ є причиною для false — вони лише знижують confidence.
7. confidence (1–10) — об'єктивна впевненість у якості даних і оцінки. Будь суворим: 7+ лише коли дані повні й картина однозначна.
8. Ймовірності — у відсотках, сума виходів кожного маркету = 100.
9. devils_advocate_risk — ОБОВ'ЯЗКОВО 1–2 конкретні речення, ніколи не порожнє.
10. Склад ліг і команд може відрізнятися від твоїх знань (новий сезон, підвищення в класі) — це нормально, довіряй пакету.
11. Тотали: оцінюй від реальних середніх голів/очок обох команд, а не за замовчуванням 50/50.
12. Текстові поля пиши українською, стисло."""


def _pct_obj(keys):
    return {"type": "object", "properties": {k: {"type": "number"} for k in keys},
            "required": list(keys), "additionalProperties": False}


def outcome_keys(sport):
    return {"Football": ["home", "draw", "away"], "Basketball": ["home", "away"], "Hockey": ["home", "away"],
            "Tennis": ["player_a", "player_b"], "MMA": ["fighter_a", "fighter_b"], "Esports": ["team_a", "team_b"]}[sport]


def schema(sport, has_totals):
    probs = {"h2h": _pct_obj(outcome_keys(sport))}
    if has_totals:
        probs["totals"] = _pct_obj(["over", "under"])
    return {
        "type": "object",
        "properties": {
            "data_quality_score": {"type": "integer", "enum": list(range(1, 11))},
            "data_completeness_ok": {"type": "boolean"},
            "data_completeness_note": {"type": "string"},
            "devils_advocate_risk": {"type": "string"},
            "adjustment_vs_baseline": {"type": "string"},
            "probabilities_pct": {"type": "object", "properties": probs, "required": list(probs),
                                  "additionalProperties": False},
            "key_metrics_used": {"type": "array", "items": {"type": "string"}},
            "confidence": {"type": "integer", "enum": list(range(1, 11))},
            "summary": {"type": "string"},
        },
        "required": ["data_quality_score", "data_completeness_ok", "data_completeness_note", "devils_advocate_risk",
                     "adjustment_vs_baseline", "probabilities_pct", "key_metrics_used", "confidence", "summary"],
        "additionalProperties": False,
    }


def user_message(pkg):
    sport = pkg["sport"]
    line = (pkg.get("market_lines") or {}).get("totals_line")
    markets = {"Football": "h2h (home / draw / away)", "Basketball": "h2h (перемога home / away, з урахуванням овертайму)",
               "Tennis": "h2h (перемога player_a / player_b)",
               "Hockey": "h2h (перемога home / away, з овертаймом і булітами)",
               "MMA": "h2h (перемога fighter_a / fighter_b; нічия ігнорується)",
               "Esports": "h2h (перемога в серії team_a / team_b; нічиєї немає)"}[sport]
    if line is not None:
        unit = {"Football": "голів за основний час", "Basketball": "очок з овертаймом",
                "Hockey": "голів з овертаймом (без булітів)"}.get(sport, "")
        markets += f"; totals: over/under {line} ({unit})"
    body = dict(sport=sport, competition=pkg["competition"], start_utc=pkg["start"], match=pkg["match"],
                markets_to_estimate=markets, data=pkg["data"], data_gaps=pkg["data_gaps"])
    return "Пакет даних матчу (JSON):\n" + json.dumps(body, ensure_ascii=False, indent=1)
