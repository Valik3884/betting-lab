"""The Odds API: коефіцієнти (безкоштовний тариф, 500 кредитів/міс). Ціна виклику = к-сть маркетів × регіонів."""
import os, json, datetime as dt
from .common import http_json, utcnow, ROOT, safe_url

API = "https://api.the-odds-api.com/v4"
LOG = os.path.join(ROOT, "data", "odds_credits.json")
MONTH_CAP = 480  # залишаємо запас з 500


def _key():
    k = os.environ.get("ODDS_API_KEY")
    if not k:
        raise SystemExit("ODDS_API_KEY не задано")
    return k


def credits_used_this_month():
    try:
        d = json.load(open(LOG, encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return d.get(utcnow().strftime("%Y-%m"), 0)


def _log(cost):
    try:
        d = json.load(open(LOG, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    m = utcnow().strftime("%Y-%m")
    d[m] = d.get(m, 0) + cost
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    json.dump(d, open(LOG, "w", encoding="utf-8"), indent=1)


def active_sports():
    """Список активних видів спорту — безкоштовно (0 кредитів)."""
    return http_json(f"{API}/sports/?apiKey={_key()}", ttl=6 * 3600)


def odds(sport_key, markets):
    cost = len(markets.split(","))
    if credits_used_this_month() + cost > MONTH_CAP:
        raise RuntimeError(f"ліміт кредитів на місяць ({MONTH_CAP}) — {sport_key} пропущено")
    url = f"{API}/sports/{sport_key}/odds/?apiKey={_key()}&regions=eu&markets={markets}&oddsFormat=decimal&dateFormat=iso"
    data = http_json(url, ttl=1800)
    _log(cost)
    return data


MIN_BOOKS = 3


def consensus(event, market, point=None, ways=None):
    """Середня ймовірність без маржі по всіх букмекерах + найкращий коефіцієнт на кожен вихід.
    ways — скільки виходів має бути в маркеті букмекера (2 = переможець з овертаймом, 3 = 1X2 основного часу).
    Без цього фільтра в NHL змішувались 2-way і 3-way лінії (помилка 28.12) — порівняння з моделлю ставало хибним."""
    probs, best, books, prices = {}, {}, 0, {}
    for bm in event.get("bookmakers", []):
        mk = next((m for m in bm.get("markets", []) if m["key"] == market), None)
        if not mk:
            continue
        outs = [o for o in mk["outcomes"] if point is None or o.get("point") == point]
        if len(outs) < 2 or (ways and len(outs) != ways):
            continue
        inv = {o["name"]: 1 / o["price"] for o in outs if o["price"] > 1}
        s = sum(inv.values())
        books += 1
        for name, v in inv.items():
            probs.setdefault(name, []).append(v / s)
            prices.setdefault(name, []).append(o_price(outs, name))
            if o_price(outs, name) > best.get(name, (0, ""))[0]:
                best[name] = (o_price(outs, name), bm["key"])
    if books < (MIN_BOOKS if ways else 1):
        return None
    return dict(books=books, novig={k: round(sum(v) / len(v), 4) for k, v in probs.items()},
                best={k: dict(price=p, book=b) for k, (p, b) in best.items()},
                median={k: round(sorted(v)[len(v) // 2], 2) for k, v in prices.items()})


def o_price(outs, name):
    return next(o["price"] for o in outs if o["name"] == name)


def main_total_line(event):
    """Найпопулярніша лінія тоталу серед букмекерів."""
    cnt = {}
    for bm in event.get("bookmakers", []):
        for m in bm.get("markets", []):
            if m["key"] == "totals":
                for o in m["outcomes"]:
                    if o.get("point") is not None:
                        cnt[o["point"]] = cnt.get(o["point"], 0) + 1
    return max(cnt, key=cnt.get) if cnt else None
