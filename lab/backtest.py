"""Крок 2: тестовий прогін на минулих матчах (дані «станом на момент матчу»).

python -m lab.backtest build          — зібрати пакети (12 футбол з коефіцієнтами закриття + 8 NBA)
python -m lab.backtest run [N]         — надіслати перші N пакетів у Claude (Batch)
python -m lab.backtest report          — перевірки JSON/фільтрів + результати
Обмеження тесту: для NBA немає минулих коефіцієнтів; травми/таблиця «станом на дату» недоступні → прибрані з пакета.
"""
import csv, io, json, os, sys, datetime as dt
from .common import http_json, parse_utc, name_sim, save_json, ROOT
from . import espn, llm, decide, baseline

OUT = os.path.join(ROOT, "data", "backtest")
TAG = os.environ.get("BT_TAG", "")  # напр. _v2
FD = {"eng.1": ("E0", "АПЛ"), "esp.1": ("SP1", "Ла Ліга")}


def fd_rows(code):
    t = http_json(f"https://www.football-data.co.uk/mmz4281/2627/{code}.csv", ttl=86400, raw=True)
    return list(csv.DictReader(io.StringIO(t)))


def fd_market(r):
    f = lambda k: float(r[k]) if r.get(k) else None
    h, d, a, o, u = f("AvgCH"), f("AvgCD"), f("AvgCA"), f("AvgC>2.5"), f("AvgC<2.5")
    if not all((h, d, a)):
        return None, None

    def nv(ps):
        inv = [1 / p for p in ps]
        return [x / sum(inv) for x in inv]
    return h, (d, a, o, u, nv([h, d, a]), nv([o, u]) if o and u else None)


def build_soccer(n_per_league):
    pkgs, results = [], {}
    for league, (code, title) in FD.items():
        rows = [r for r in fd_rows(code) if r.get("AvgCH")]
        rows = rows[-n_per_league:]
        for r in rows:
            day = dt.datetime.strptime(r["Date"], "%d/%m/%Y")
            start = day.replace(tzinfo=dt.timezone.utc)
            fxs = espn.fixtures(f"soccer/{league}", start - dt.timedelta(hours=12), start + dt.timedelta(hours=36), include_completed=True)
            fx = max(fxs, key=lambda x: min(name_sim(x["home"], r["HomeTeam"]), name_sim(x["away"], r["AwayTeam"])), default=None)
            if not fx or min(name_sim(fx["home"], r["HomeTeam"]), name_sim(fx["away"], r["AwayTeam"])) < 0.5:
                print("  не зіставлено:", r["HomeTeam"], r["AwayTeam"])
                continue
            data, gaps = espn.soccer_package(league, fx, table={})
            gaps.append("турнірна таблиця недоступна (тест на минулих матчах)")
            h, (d, a, o, u, nv3, nv2) = fd_market(r)
            pid = f"fb-{fx['espn_id']}"
            mb = {"h2h": {"median": {fx["home"]: h, "Draw": d, fx["away"]: a},
                          "novig": {fx["home"]: nv3[0], "Draw": nv3[1], fx["away"]: nv3[2]}, "books": "avg closing"}}
            if o and u:
                mb["totals"] = {"line": 2.5, "median": {"Over": o, "Under": u}, "novig": {"Over": nv2[0], "Under": nv2[1]}}
            pkgs.append(dict(id=pid, sport="Football", competition=title, start=fx["start"],
                             match=f"{fx['home']} vs {fx['away']}", data=data, data_gaps=gaps,
                             market_lines={"totals_line": 2.5 if o and u else None}, _market=mb))
            results[pid] = dict(home=int(r["FTHG"]), away=int(r["FTAG"]))
    return pkgs, results


def build_nba(n, day_from, day_to):
    pkgs, results = [], {}
    fxs = espn.fixtures("basketball/nba", day_from, day_to, include_completed=True)
    for fx in fxs[:n]:
        data, gaps = espn.nba_package(fx, injuries={})
        gaps = [g for g in gaps if "травм" not in g] + ["травми станом на дату матчу недоступні (тест)"]
        for side in ("home", "away"):
            data[side]["injuries"] = None
            data[side]["record"] = None  # поточний баланс включає майбутні матчі — прибрано
        pid = f"nba-{fx['espn_id']}"
        pkgs.append(dict(id=pid, sport="Basketball", competition="NBA", start=fx["start"],
                         match=f"{fx['away']} @ {fx['home']}", data=data, data_gaps=gaps,
                         market_lines={"totals_line": None}, _market=None))
        results[pid] = dict(home=fx["home_score"], away=fx["away_score"])
    return pkgs, results


def outcome_happened(pkg, market, outcome, res):
    h, a = res["home"], res["away"]
    if market == "totals":
        line = pkg["market_lines"]["totals_line"]
        return (h + a > line) if outcome == "over" else (h + a < line)
    return {"home": h > a, "away": a > h, "draw": h == a}[outcome]


def cmd_build():
    s, rs = build_soccer(6)
    b, rb = build_nba(10, dt.datetime(2026, 12, 26, tzinfo=dt.timezone.utc), dt.datetime(2026, 12, 28, 12, tzinfo=dt.timezone.utc))
    for p in s + b:
        p["data"]["baseline_model"] = baseline.compute(p["sport"], p["data"], p["market_lines"]["totals_line"])
    save_json(os.path.join(OUT, "packages.json"), s + b)
    save_json(os.path.join(OUT, "results.json"), {**rs, **rb})
    print(f"Пакетів: футбол {len(s)}, NBA {len(b)}")


def cmd_run(n):
    pkgs = json.load(open(os.path.join(OUT, "packages.json"), encoding="utf-8"))
    done_path = os.path.join(OUT, f"model{TAG}.json")
    done = json.load(open(done_path, encoding="utf-8")) if os.path.exists(done_path) else {}
    todo = [p for p in pkgs if p["id"] not in done]
    todo = ([p for p in todo if p["sport"] == "Football"] + [p for p in todo if p["sport"] != "Football"])[:n]
    clean = [{k: v for k, v in p.items() if not k.startswith("_")} for p in todo]  # коефіцієнти моделі не йдуть
    out, cost = llm.run_batch(clean, poll_every=20)
    done.update(out)
    save_json(done_path, done)


def cmd_report():
    pkgs = json.load(open(os.path.join(OUT, "packages.json"), encoding="utf-8"))
    res = json.load(open(os.path.join(OUT, "results.json"), encoding="utf-8"))
    model = json.load(open(os.path.join(OUT, f"model{TAG}.json"), encoding="utf-8"))
    led = json.load(open(llm.LEDGER, encoding="utf-8"))
    rows, brier, brier_mkt, ok_json = [], [], [], 0
    for p in pkgs:
        m = model.get(p["id"])
        if not m:
            continue
        if "_error" in m:
            rows.append(f"✗ {p['match']}: помилка {m['_error']}")
            continue
        ok_json += 1
        d = decide.decide(p, m, p.get("_market"))
        r = res[p["id"]]
        # Brier по h2h (усі виходи): моя модель vs ринок без маржі
        probs = d["_all_probs_pct"]["h2h"]
        bs = sum((probs[k] / 100 - (1 if outcome_happened(p, "h2h", k, r) else 0)) ** 2 for k in probs)
        brier.append(bs)
        mb = p.get("_market")
        if mb:
            nv = mb["h2h"]["novig"]
            keys = {"home": p["data"]["home"]["team"], "away": p["data"]["away"]["team"], "draw": "Draw"}
            bm = sum((nv[keys[k]] - (1 if outcome_happened(p, "h2h", k, r) else 0)) ** 2 for k in probs)
            brier_mkt.append(bm)
        hit = ""
        if d["decision"] == "BET":
            c = d["_candidate"]
            hit = "✅ ЗАЙШЛО" if outcome_happened(p, c["market"], c["outcome"], r) else "❌ не зайшло"
        rows.append(f"{d['decision']:4s} {d['skip_code']:15s} {p['match'][:40]:40s} рах. {r['home']}-{r['away']} | "
                    f"h2h {probs} | conf {d['confidence']} | pick {d['pick']} @ {d['market_comparison']['market_odds']} "
                    f"edge {d['market_comparison']['edge_pct']}% stake {d['suggested_stake_pct']}% {hit}"
                    + (f" | ⚠ {d['_warnings']}" if d['_warnings'] else ""))
    print("\n".join(rows))
    n = len([p for p in pkgs if p["id"] in model])
    print(f"\nВалідний JSON: {ok_json}/{n}")
    if brier:
        print(f"Brier h2h (менше = краще): моя модель {sum(brier) / len(brier):.3f} на {len(brier)} матчах")
    if brier_mkt:
        sb = [b for b, p in zip(brier, [p for p in pkgs if p['id'] in model and '_error' not in model[p['id']]]) if p.get('_market')]
        print(f"   футбол: модель {sum(sb) / len(sb):.3f} vs ринок {sum(brier_mkt) / len(brier_mkt):.3f} ({len(brier_mkt)} матчів)")
    print(f"Витрачено на Claude усього: ${led['total']:.4f}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
    a = sys.argv[1:]
    {"build": lambda: cmd_build(), "run": lambda: cmd_run(int(a[1]) if len(a) > 1 else 20),
     "report": lambda: cmd_report()}[a[0]]()
