"""Порівняння з ринком і 5 фільтрів — лише код, без моделі.

Ціна для розрахунку — МЕДІАНА серед букмекерів (консервативно: не найкраща ціна, яку не всюди можна взяти).
"""
from .common import name_sim

ODDS_MIN, ODDS_MAX = 1.35, 3.50
CONF_FLOOR = 5  # тестовий період (рішення користувача 28.12); значення впевненості зберігається в журналі для порівняння 5–6 vs 7+
MIN_EDGE, MAX_EDGE = 3.5, 25.0
KELLY_FRACTION, STAKE_MIN, STAKE_MAX = 0.25, 0.5, 3.0


def _norm_probs(d):
    s = sum(d.values())
    if s <= 0:
        raise ValueError("сума ймовірностей = 0")
    return {k: v * 100 / s for k, v in d.items()}, abs(s - 100)


def _market_name(outcome, sport, mb, pkg):
    """Ключ виходу моделі → назва виходу в коефіцієнтах (команда/гравець/Draw/Over/Under)."""
    if outcome in ("over", "under"):
        return outcome.capitalize()
    if outcome == "draw":
        return "Draw"
    d = pkg["data"]
    who = {"home": (d.get("home") or {}).get("team"), "away": (d.get("away") or {}).get("team"),
           "team_a": (d.get("team_a") or {}).get("team"), "team_b": (d.get("team_b") or {}).get("team"),
           "player_a": (d.get("player_a") or {}).get("player"), "player_b": (d.get("player_b") or {}).get("player"),
           "fighter_a": (d.get("fighter_a") or {}).get("fighter"), "fighter_b": (d.get("fighter_b") or {}).get("fighter")}.get(outcome)
    names = list((mb.get("h2h") or {}).get("median", {}).keys())
    best = max(names, key=lambda n: name_sim(who, n), default=None)
    return best if best and name_sim(who, best) >= 0.5 else None


def _label(market, outcome, sport, pkg, line):
    if market == "totals":
        return f"Total {line}", f"{outcome.capitalize()} {line}"
    lab = {"home": "Home win", "away": "Away win", "draw": "Draw", "player_a": "Player A win", "player_b": "Player B win",
           "fighter_a": "Fighter A win", "fighter_b": "Fighter B win",
           "team_a": "Team A win", "team_b": "Team B win"}[outcome]
    d = pkg["data"]
    who = {"home": (d.get("home") or {}).get("team"), "away": (d.get("away") or {}).get("team"),
           "team_a": (d.get("team_a") or {}).get("team"), "team_b": (d.get("team_b") or {}).get("team"),
           "player_a": (d.get("player_a") or {}).get("player"), "player_b": (d.get("player_b") or {}).get("player"),
           "fighter_a": (d.get("fighter_a") or {}).get("fighter"), "fighter_b": (d.get("fighter_b") or {}).get("fighter")}.get(outcome)
    return ("1X2" if sport == "Football" else "Moneyline"), (f"{who} win" if who else lab)


def kelly_stake(p_pct, odds):
    p, b = p_pct / 100, odds - 1
    k = ((b * p - (1 - p)) / b) * KELLY_FRACTION
    return min(max(round(k * 100, 2), STAKE_MIN), STAKE_MAX)


def decide(pkg, model, mb):
    """Повертає запис у форматі JSON-схеми користувача + усі ймовірності для калібрування."""
    sport = pkg["sport"]
    line = (pkg.get("market_lines") or {}).get("totals_line")
    cands, warn = [], []
    probs_all = {}
    for market, raw in model["probabilities_pct"].items():
        probs, dev = _norm_probs(raw)
        if dev > 3:
            warn.append(f"{market}: сума ймовірностей {100 + dev:.1f}% → нормалізовано")
        probs_all[market] = {k: round(v, 2) for k, v in probs.items()}
        mkt = (mb or {}).get(market) or {}
        for outcome, p in probs.items():
            name = _market_name(outcome, sport, mb or {}, pkg) if mb else None
            price = (mkt.get("median") or {}).get(name)
            novig = (mkt.get("novig") or {}).get(name)
            if not price or p <= 0:
                continue
            fair = round(100 / p, 2)
            edge = round((price / fair - 1) * 100, 2)
            cands.append(dict(market=market, outcome=outcome, p=round(p, 2), fair=fair, price=price,
                              implied=round(novig * 100, 2) if novig else None, edge=edge))

    if not (model.get("devils_advocate_risk") or "").strip():
        warn.append("порожній devils_advocate_risk")
    in_range = [c for c in cands if ODDS_MIN <= c["price"] <= ODDS_MAX]
    pick = max(in_range, key=lambda c: c["edge"]) if in_range else (max(cands, key=lambda c: c["edge"]) if cands else None)

    def skip(code, reason):
        return code, reason

    if not model["data_completeness_ok"]:
        code, reason = skip("LOW_DATA", model["data_completeness_note"][:200] or "нестача даних")
    elif not cands:
        code, reason = skip("ODDS_RANGE", "немає ринкових коефіцієнтів")
    elif not in_range:
        code, reason = skip("ODDS_RANGE", "усі коефіцієнти поза 1.35–3.50")
    elif model["confidence"] < CONF_FLOOR:
        code, reason = skip("LOW_CONFIDENCE", f"впевненість {model['confidence']} < {CONF_FLOOR}")
    elif pick["edge"] < MIN_EDGE:
        code, reason = skip("LOW_EDGE", f"найкращий edge {pick['edge']}% < {MIN_EDGE}%")
    elif pick["edge"] > MAX_EDGE:
        code, reason = skip("SUSPICIOUS_EDGE", "Suspicious edge - likely missing info")
    else:
        code, reason = "NONE", None
    bet = code == "NONE"
    market_label, pick_label = _label(pick["market"], pick["outcome"], sport, pkg, line) if pick else (None, None)
    return {
        "decision": "BET" if bet else "SKIP",
        "skip_code": code,
        "skip_reason": reason,
        "sport": sport,
        "match": pkg["match"],
        "market": market_label,
        "pick": pick_label if bet else None,
        "data_quality_score": model["data_quality_score"],
        "blind_analysis": {
            "estimated_prob_pct": pick["p"] if pick else None,
            "fair_odds": pick["fair"] if pick else None,
            "key_metrics_used": model["key_metrics_used"],
            "devils_advocate_risk": model["devils_advocate_risk"],
        },
        "market_comparison": {
            "market_odds": pick["price"] if pick else None,
            "implied_market_prob_pct": pick["implied"] if pick else None,
            "edge_pct": pick["edge"] if pick else None,
        },
        "confidence": model["confidence"],
        "suggested_stake_pct": kelly_stake(pick["p"], pick["price"]) if bet else 0.0,
        "summary": model["summary"],
        # службове: для калібрування й аудиту
        "_candidate": {"market": pick["market"], "outcome": pick["outcome"]} if pick else None,
        "_all_probs_pct": probs_all,
        "_all_candidates": cands,
        "_warnings": warn,
    }
