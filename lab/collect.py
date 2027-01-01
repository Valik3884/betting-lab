"""Крок 1: збір матчів, коефіцієнтів і статистики на найближчі години (за конфігом lab/config.py).

python -m lab.collect [--hours 25] [--only nba,epl] [--no-odds]
Результат: data/<дата>/packages.json (дані для моделі БЕЗ коефіцієнтів) і market.json (коефіцієнти — лише для коду).
Кожен пакет має category: core | test | test2.
"""
import argparse, datetime as dt, os, sys, traceback
from .common import utcnow, parse_utc, name_sim, save_json, ROOT
from . import espn, odds, tennis, config, baseline, esports

ODDS_MIN, ODDS_MAX = 1.35, 3.50


def match_event(a, b, start, events):
    """Шукає подію The Odds API для пари назв і часу (±3 год)."""
    best, score = None, 0.0
    for ev in events:
        t = parse_utc(ev["commence_time"])
        if abs((t - start).total_seconds()) > 3 * 3600:
            continue
        s = max(min(name_sim(a, ev["home_team"]), name_sim(b, ev["away_team"])),
                min(name_sim(a, ev["away_team"]), name_sim(b, ev["home_team"])))
        if s > score:
            best, score = ev, s
    return best if score >= 0.5 else None


def market_block(ev, with_totals, sport):
    ways = 3 if sport == "Football" else 2  # хокей/баскетбол/теніс/MMA: лише 2-way (з овертаймом), як рахує модель
    out = {"odds_event_id": ev["id"], "home_team": ev["home_team"], "away_team": ev["away_team"],
           "h2h": odds.consensus(ev, "h2h", ways=ways)}
    if with_totals:
        line = odds.main_total_line(ev)
        if line is not None:
            out["totals"] = dict(line=line, **(odds.consensus(ev, "totals", line) or {}))
    return out


def in_range(mb):
    prices = [v for k in ("h2h", "totals") for v in ((mb.get(k) or {}).get("median") or {}).values()]
    return any(ODDS_MIN <= p <= ODDS_MAX for p in prices)


class Budget:
    """Кредити The Odds API: core має пріоритет, test відпадає першим."""
    def __init__(self, use):
        self.use = use
        self.spent_run = 0

    def can(self, lg):
        if not self.use:
            return False
        cost = len(lg["markets"].split(","))
        left = config.ODDS_MONTH_CAP - odds.credits_used_this_month()
        need = cost + (config.TEST_RESERVE if lg["category"] != "core" else 0)
        return left >= need


def _base(rec):
    return {k: rec[k] for k in ("id", "category", "league", "sport", "competition", "start", "match")}


def run(hours, only, use_odds):
    now = utcnow()
    start, end = now + dt.timedelta(hours=1), now + dt.timedelta(hours=hours)
    packages, market, skipped, errors, credit_log = [], {}, [], [], []
    budget = Budget(use_odds)
    active = {s["key"] for s in odds.active_sports()} if use_odds else set()

    def get_odds(lg, key):
        if key not in active:
            return []
        if not budget.can(lg):
            errors.append(f"{lg['competition']}: пропущено — бракує кредитів The Odds API")
            return []
        evs = odds.odds(key, lg["markets"])
        credit_log.append((lg["key"], key, len(lg["markets"].split(","))))
        return evs

    def add(lg, pkg_id, start_iso, title, data, gaps, ev, mb=None):
        if mb is None:
            mb = market_block(ev, "totals" in lg["markets"], lg["sport"]) if ev else None
        rec = dict(id=pkg_id, category=lg["category"], league=lg["key"], sport=lg["sport"],
                   competition=data.pop("_competition", lg["competition"]), start=start_iso, match=title,
                   data=data, data_gaps=gaps, market_lines={"totals_line": (mb or {}).get("totals", {}).get("line")})
        if mb:
            market[pkg_id] = mb
        rec["data"]["baseline_model"] = baseline.compute(lg["sport"], rec["data"], rec["market_lines"]["totals_line"])
        # дешеві фільтри ДО виклику моделі (економія бюджету)
        if use_odds and not mb:
            skipped.append(dict(**_base(rec), code="NO_ODDS", reason="немає коефіцієнтів"))
        elif use_odds and not in_range(mb):
            skipped.append(dict(**_base(rec), code="ODDS_RANGE", reason="усі коефіцієнти поза 1.35–3.50"))
        elif any("менше 5" in g or g.startswith("лише") for g in gaps):
            skipped.append(dict(**_base(rec), code="LOW_DATA", reason="; ".join(gaps)[:300]))
        else:
            packages.append(rec)

    for lg in config.enabled():
        if only and lg["key"] not in only:
            continue
        try:
            sp = lg["sport"]
            if sp in ("Basketball", "Hockey", "Football"):
                fxs = espn.fixtures(lg["espn"], start, end)
                if not fxs:
                    continue  # немає матчів у вікні — кредити не витрачаємо
                evs = get_odds(lg, lg["odds"])
                nba = sp == "Basketball" and lg["espn"] == "basketball/nba"
                inj = espn.nba_injuries() if nba else espn.nhl_injuries() if sp == "Hockey" else None
                table = espn.soccer_standings(lg["espn"].split("/")[1]) if sp == "Football" else None
                for fx in fxs:
                    ev = match_event(fx["home"], fx["away"], parse_utc(fx["start"]), evs)
                    if sp == "Basketball":
                        data, gaps = espn.nba_package(fx, inj or {}, lg["espn"], lg.get("level", "nba"))
                    elif sp == "Hockey":
                        data, gaps = espn.nhl_package(fx, inj)
                    else:
                        data, gaps = espn.soccer_package(lg["espn"].split("/")[1], fx, table)
                    title = f"{fx['home']} vs {fx['away']}" if sp == "Football" else f"{fx['away']} @ {fx['home']}"
                    add(lg, f"{lg['key']}-{fx['espn_id']}", fx["start"], title, data, gaps, ev)
            elif sp == "Tennis":
                up, done = espn.tennis_window(lg["tour"], days_back=21, days_fwd=max(1, hours // 24 + 1))
                up = [m for m in up if start <= parse_utc(m["start"]) < end]
                if not up:
                    continue
                evs = []
                for k in sorted(k for k in active if k.startswith(lg["odds_prefix"])):
                    evs += get_odds(lg, k)
                elo = tennis.elo_table(lg["tour"])
                for m in up:
                    data, gaps = tennis.tennis_package(m, lg["tour"], elo, done)
                    critical = [g for g in gaps if "немає в топ-100" in g or "невідоме" in g or g.split(":")[-1].strip().startswith("лише")]
                    data["_competition"] = f"{lg['competition']} {m['tournament']}"
                    add(lg, f"{lg['key']}-{m['id']}", m["start"], f"{m['a']} vs {m['b']}", data,
                        (["лише: " + "; ".join(critical)] if critical else gaps),
                        match_event(m["a"], m["b"], parse_utc(m["start"]), evs))
            elif sp == "MMA":
                fights = espn.mma_fights(start, end)
                if not fights:
                    continue
                evs = get_odds(lg, lg["odds"])
                for f in fights:
                    data, gaps = espn.mma_package(f)
                    add(lg, f"{lg['key']}-{f['id']}", f["start"], f"{f['a']['name']} vs {f['b']['name']}", data, gaps,
                        match_event(f["a"]["name"], f["b"]["name"], parse_utc(f["start"]), evs))
        except Exception as e:
            errors.append(f"{lg['competition']}: {e}")
            traceback.print_exc()

    # кіберспорт (Test 3): окреме джерело, жорсткий ліміт матчів і запитів; пропущені кодом — не журналимо (не витрачаємо запити на закриття)
    es_lg = [lg for lg in config.enabled() if lg["sport"] == "Esports" and (not only or lg["key"] in only)]
    if es_lg and use_odds:
        try:
            from . import journal
            J = journal.load()
            have = {r["id"] for r in J}
            found, errs = esports.collect(es_lg, start, end, J)
            errors += errs
            taken = 0
            for lg, pid, st, title, data, gaps, mb in found:
                if taken >= esports.MAX_PER_DAY or pid in have:
                    continue
                n_pk = len(packages)
                n_sk = len(skipped)
                add(lg, pid, st, title, data, gaps, None, mb)
                if len(packages) > n_pk:
                    taken += 1
                del skipped[n_sk:]
        except Exception as e:
            errors.append(f"Кіберспорт: {e}")
            traceback.print_exc()

    out = os.path.join(ROOT, "data", now.strftime("%Y-%m-%d"))
    meta = dict(created_at=now.isoformat(), window=[start.isoformat(), end.isoformat()], credits_this_run=credit_log,
                odds_credits_month=odds.credits_used_this_month() if use_odds else None, errors=errors)
    save_json(os.path.join(out, "packages.json"), dict(meta=meta, packages=packages, skipped=skipped))
    save_json(os.path.join(out, "market.json"), market)
    print(f"Вікно {start:%d.%m %H:%M}–{end:%d.%m %H:%M} UTC | до моделі: {len(packages)} | відсіяно кодом: {len(skipped)} | "
          f"кредитів цього запуску: {sum(c for *_, c in credit_log)} | цього місяця: {meta['odds_credits_month']}")
    for p in packages:
        print(f"  → [{p['category']}] {p['competition'][:22]:22s} {p['start'][5:16]} {p['match']}")
    for s in skipped:
        print(f"  ✗ [{s['category']}] {s['code']:10s} {s['match']} — {s['reason'][:80]}")
    for e in errors:
        print("  ПОМИЛКА:", e)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=25)
    ap.add_argument("--only", default="")
    ap.add_argument("--no-odds", action="store_true")
    a = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, ".env"))
    except ImportError:
        pass
    run(a.hours, set(filter(None, a.only.split(","))), not a.no_odds)
