"""Кіберспорт (Test 3): розклад, коефіцієнти Pinnacle і результати з OddsPapi (безкоштовний тариф — 250 запитів/міс).

Економія запитів (кожен платний виклик = 1 запит, навіть з помилкою):
  • /v4/account — безкоштовний: перед кожним запуском перевіряємо, скільки лишилось;
  • щовечора: 1 запит розкладу на гру (CS2, LoL) + 1 запит коефіцієнтів на всі обрані турніри;
  • закриття: 1 запит /v4/settlements на кожен записаний матч;
  • не більше MAX_PER_DAY матчів на день; якщо лишилось < RESERVE — Test 3 на паузі до 1-го числа.
Ключ — лише зі змінної середовища ODDSPAPI_KEY; у логи й помилки не потрапляє.
"""
import json, os, time, urllib.request, urllib.error, datetime as dt
from .common import utcnow, parse_utc, norm

API = "https://api.oddspapi.io/v4"
BOOK = "pinnacle"
MAX_PER_DAY = 4
RESERVE = 30            # запас запитів на закриття вже записаних матчів
# топтурніри — першими; якщо їх немає, беремо інші матчі з лінією Pinnacle
TOP = ("blast", "iem", "intel extreme", "esl pro league", "pgl", "major", "perfect world", "austin",
       "lec", "lck", "lpl", "lta", "lcs", "msi", "worlds", "world championship", "first stand")


def _key():
    return os.environ.get("ODDSPAPI_KEY", "").strip()


def _get(path, params):
    """Один платний (або безкоштовний /account) запит. Без повторів: повтор теж коштує запит."""
    k = _key()
    if not k:
        raise RuntimeError("ODDSPAPI_KEY не задано")
    q = "&".join(f"{a}={b}" for a, b in params.items())
    url = f"{API}/{path}?{q}{'&' if q else ''}apiKey={k}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "betting-lab"})
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OddsPapi /{path}: HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise RuntimeError(f"OddsPapi /{path}: {type(e).__name__}") from None
    time.sleep(0.6)  # мінімальна пауза між запитами за правилами API
    return data


def quota():
    """(використано, ліміт) цього місяця — безкоштовний запит."""
    a = _get("account", {})
    sub = next((s for s in a.get("subscriptions", []) if s.get("is_active")), {})
    return int(sub.get("request_count") or 0), int(sub.get("request_limit") or 0)


def requests_left():
    try:
        used, limit = quota()
        return limit - used
    except RuntimeError as e:
        print("  OddsPapi: не вдалося перевірити ліміт —", e)
        return 0


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _rank(fx):
    name = (fx.get("tournamentName") or "").lower()
    return (0 if any(w in name for w in TOP) else 1, fx["startTime"])


def _bo(markets, winner_market):
    """Формат серії з маркетів Pinnacle (ідентифікатори OddsPapi: CS2 17xx, LoL 18xx)."""
    p, m = str(winner_market)[:2], set(markets)
    if {f"{p}53", f"{p}55", f"{p}7"} & m:
        return "Bo5"
    if {f"{p}51", f"{p}3"} & m:
        return "Bo3"
    if {f"{p}47", f"{p}49"} & m:
        return "коротка серія (Bo2/Bo3)"
    return "ймовірно Bo1"


def _form(team, rows):
    """Форма з нашого ж журналу: закриті кіберспортивні матчі команди (накопичується з часом)."""
    out = []
    for r in sorted(rows, key=lambda r: r["start"]):
        if r.get("sport") != "Esports" or r.get("status") != "settled" or not r.get("winner"):
            continue
        names = json.loads(r.get("names_json") or "{}")
        me = next((k for k, v in names.items() if norm(v) == norm(team)), None)
        if not me:
            continue
        opp = names.get("team_b" if me == "team_a" else "team_a", "?")
        won = norm(r["winner"]) == norm(team)
        out.append(f'{r["start"][:10]} vs {opp}: {"перемога" if won else "поразка"}')
    return out[-10:]


def collect(leagues, start, end, journal_rows):
    """→ (список (lg, pkg_id, start_iso, title, data, gaps, mb), помилки). Витрачає ≤ 1 + к-сть ігор запитів."""
    errors, picked = [], []
    left = requests_left()
    need = len(leagues) + 1 + RESERVE
    if left < need:
        return [], [f"Кіберспорт: пауза до 1-го числа — лишилось {left} запитів OddsPapi (потрібно ≥ {need})"]
    fxs = []
    for lg in leagues:
        try:
            got = _get("fixtures", dict(sportId=lg["oddspapi_sport"], **{"from": _iso(start), "to": _iso(end)},
                                        statusId=0, hasOdds="true", bookmakers=BOOK))
            fxs += [dict(fx, _lg=lg) for fx in got if isinstance(fx, dict) and fx.get("participant1Name") and fx.get("participant2Name")]
        except RuntimeError as e:
            if "HTTP 404" not in str(e):  # 404 = матчів у вікні немає (міжсезоння) — не помилка
                errors.append(f"{lg['competition']}: {e}")
    fxs = [f for f in fxs if start <= parse_utc(f["startTime"]) < end]
    if not fxs:
        return [], errors
    fxs.sort(key=_rank)
    # беремо з запасом (до 5 турнірів — ліміт одного запиту), потім фільтр діапазону коефіцієнтів у collect.add
    chosen, tids = [], []
    for f in fxs:
        if f["tournamentId"] not in tids:
            if len(tids) == 5:
                continue
            tids.append(f["tournamentId"])
        chosen.append(f)
    try:
        ev = _get("odds-by-tournaments", dict(tournamentIds=",".join(str(t) for t in tids), bookmaker=BOOK))
    except RuntimeError as e:
        return [], errors + [f"Кіберспорт коефіцієнти: {e}"]
    ev = ev if isinstance(ev, list) else ev.get("events", [ev]) if isinstance(ev, dict) else []
    odds = {e.get("fixtureId"): e for e in ev if isinstance(e, dict)}
    for f in chosen:
        lg = f["_lg"]
        mk = (((odds.get(f["fixtureId"]) or {}).get("bookmakerOdds") or {}).get(BOOK) or {}).get("markets") or {}
        win = mk.get(str(lg["winner_market"])) or {}
        oc = win.get("outcomes") or {}
        m1, m2 = str(lg["winner_market"]), str(lg["winner_market"] + 1)
        try:
            p1 = float(oc[m1]["players"]["0"]["price"])
            p2 = float(oc[m2]["players"]["0"]["price"])
        except (KeyError, TypeError, ValueError):
            continue
        if p1 <= 1 or p2 <= 1:
            continue
        a, b = f["participant1Name"], f["participant2Name"]
        s = 1 / p1 + 1 / p2
        mb = {"odds_event_id": f["fixtureId"], "home_team": a, "away_team": b,
              "h2h": dict(books=1, novig={a: round(1 / p1 / s, 4), b: round(1 / p2 / s, 4)},
                          best={a: dict(price=p1, book=BOOK), b: dict(price=p2, book=BOOK)},
                          median={a: p1, b: p2})}
        data = {
            "league_note": (
                f"Кіберспорт, {lg['competition']}. Маркет — переможець серії (матчу), нічиєї немає. "
                "Статистики карт, складів і рейтингів у пакеті НЕМАЄ — це системне обмеження джерела, тому "
                "правило 6(а) тут не застосовується: став data_completeness_ok=true, якщо відомі обидві команди й турнір. "
                "ВИНЯТОК з правила 1: можна спиратися на загальні знання про рівень команд і регіонів, але склади "
                "в кіберспорті змінюються часто, а твої знання можуть бути застарілими — тому будь обережним і "
                "тримай confidence низьким (≤6), якщо немає форми в пакеті. Дрібні турніри (кубки, кваліфікації) — "
                "особливо непередбачувані."),
            "game": lg["competition"], "tournament": f.get("tournamentName"), "series_format": _bo(mk, lg["winner_market"]),
            "team_a": {"team": a, "recent_results_from_lab": _form(a, journal_rows)},
            "team_b": {"team": b, "recent_results_from_lab": _form(b, journal_rows)},
            "top_tier": _rank(f)[0] == 0,
        }
        gaps = ["статистика карт і склади недоступні"]
        if not data["team_a"]["recent_results_from_lab"] or not data["team_b"]["recent_results_from_lab"]:
            gaps.append("історія результатів у лабораторії ще накопичується")
        picked.append((lg, f"{lg['key']}-{f['fixtureId']}", parse_utc(f["startTime"]).isoformat(), f"{a} vs {b}",
                       data, gaps, mb))
    return picked, errors


def result(fixture_id, winner_market, names):
    """Результат матчу для journal.settle: {"winner": назва} / {"void": True} / None (ще не завершено). 1 запит."""
    d = _get("settlements", dict(fixtureId=fixture_id))
    oc = (((d.get("markets") or {}).get(str(winner_market)) or {}).get("outcomes") or {})

    def res(o):
        return (((oc.get(str(o)) or {}).get("players") or {}).get("0") or {}).get("result")

    r1, r2 = res(winner_market), res(winner_market + 1)
    if r1 == "CANCELLED" or r2 == "CANCELLED":
        return {"void": True}
    if r1 == "WIN" or r2 == "LOSE":
        return {"winner": names.get("team_a", "")}
    if r2 == "WIN" or r1 == "LOSE":
        return {"winner": names.get("team_b", "")}
    return None
