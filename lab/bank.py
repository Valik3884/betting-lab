"""4 стратегії управління банком на ОДНИХ І ТИХ САМИХ ставках (рішення користувача 29.12.2026).

Ставки (матчі, вибір, коефіцієнт) однакові для всіх — відрізняється лише розмір ставки:
  Надійна        фіксовано 1% банку
  Збалансована   ¼ Келлі, від 0.5% до 3%
  Ризикова       ½ Келлі, від 1% до 6%,      «згорів» при балансі < $10
  Екстремальна   фіксовано 10% банку,         «згорів» при балансі < $10

Правила (однакові для всіх):
- Кожен рахунок стартує з $100, окремо для core, test і test2 (12 рахунків).
- Ставка = % від балансу НА ПОЧАТОК запуску: усі ставки одного вечора рахуються від одного числа,
  тож порядок матчів у списку не впливає на розмір.
- Ліміту на вечір немає: беремо всі сигнали. Єдиний запобіжник — не поставити більше, ніж є на рахунку
  (баланс мінус гроші в ще не закритих ставках); тоді всі ставки вечора зменшуються пропорційно.
- «Згорів»: якщо на початок запуску баланс < $10 — рахунок заморожено назавжди (нові ставки не робить).

Усе рахується з data/journal.csv (єдине джерело правди), тому записані раніше ставки перераховуються автоматично.
"""
import datetime as dt
from .common import parse_utc

START = 100.0
MIN_BETS_FOR_VERDICT = 100
RUN_GAP_MIN = 20  # ставки, створені з проміжком < 20 хв, — один запуск

STRATEGIES = [
    dict(key="conservative", label="Надійна", color="#2563EB", method="flat", pct=1.0, rule="1% банку"),
    dict(key="balanced", label="Збалансована", color="#0F9D74", method="kelly", frac=0.25, lo=0.5, hi=3.0,
         rule="¼ Келлі · 0.5–3%"),
    dict(key="aggressive", label="Ризикова", color="#E8590C", method="kelly", frac=0.5, lo=1.0, hi=6.0, burn=10.0,
         rule="½ Келлі · 1–6%"),
    dict(key="extreme", label="Екстремальна", color="#9F1239", method="flat", pct=10.0, burn=10.0, rule="10% банку"),
]


def stake_pct(s, p_pct, odds):
    """Відсоток банку для стратегії s на ставку з ймовірністю p_pct (оцінка ШІ) і коефіцієнтом odds."""
    if s["method"] == "flat":
        return s["pct"]
    p, b = p_pct / 100, odds - 1
    k = (b * p - (1 - p)) / b * s["frac"] * 100
    return min(max(k, s["lo"]), s["hi"])


def pnl_of(result, stake, odds):
    if result == "W":
        return stake * (odds - 1)
    if result == "L":
        return -stake
    return 0.0  # P (повернення), V (скасовано)


def _runs(bets):
    """Групує ставки в запуски за часом створення."""
    out, cur, last = [], [], None
    for r in sorted(bets, key=lambda r: (r["created_at"], r["id"])):
        t = parse_utc(r["created_at"])
        if last is not None and t - last > dt.timedelta(minutes=RUN_GAP_MIN):
            out.append(cur)
            cur = []
        cur.append(r)
        last = t
    if cur:
        out.append(cur)
    return out


def _warsaw_date(iso):
    from zoneinfo import ZoneInfo
    return parse_utc(iso).astimezone(ZoneInfo("Europe/Warsaw")).date().isoformat()


def _settled(r):
    return r["status"] == "settled" and r["result"] in ("W", "L", "P", "V")


def simulate(rows, s):
    """Рахунок однієї стратегії по ставках однієї категорії → (зведення, {id: {stake, pnl}})."""
    bets = [r for r in rows if r["decision"] == "BET"]
    per, burned_at = {}, None
    for run in _runs(bets):
        t0 = parse_utc(run[0]["created_at"])
        done_before = [i for i, v in per.items() if v["settled_at"] and v["settled_at"] < t0]
        base = START + sum(per[i]["pnl"] for i in done_before)
        reserved = sum(v["stake"] for v in per.values() if not (v["settled_at"] and v["settled_at"] < t0))
        if burned_at is None and s.get("burn") and base < s["burn"]:
            burned_at = run[0]["created_at"]
        want = [0.0 if burned_at else base * stake_pct(s, float(r["p_pct"]), float(r["market_odds"])) / 100 for r in run]
        avail = max(base - reserved, 0.0)
        k = min(1.0, avail / sum(want)) if sum(want) > 0 else 0.0
        for r, w in zip(run, want):
            st = int(w * k * 100) / 100  # донизу до центів — ніколи не більше, ніж є
            done = _settled(r)
            per[r["id"]] = dict(stake=st, scaled=k < 1, base=round(base, 2),
                                pnl=round(pnl_of(r["result"], st, float(r["market_odds"])), 2) if done else 0.0,
                                settled_at=parse_utc(r["settled_at"]) if done and r["settled_at"] else None,
                                result=r["result"] if done else "", start=r["start"], created_at=r["created_at"])
    # послідовність закриттів → крива, просідання, серії
    closed = sorted([(v["settled_at"], v["start"], i) for i, v in per.items() if v["settled_at"]])
    bal, peak, mdd, streak, worst = START, START, 0.0, 0, 0
    by_day = {}
    for t, _, i in closed:
        v = per[i]
        bal += v["pnl"]
        peak = max(peak, bal)
        mdd = min(mdd, bal / peak - 1)
        if v["result"] == "L" and v["stake"] > 0:
            streak += 1
            worst = max(worst, streak)
        elif v["result"] == "W" and v["stake"] > 0:
            streak = 0
        by_day[_warsaw_date(t.isoformat())] = round(bal, 2)
    if burned_at is None and s.get("burn") and bal < s["burn"]:
        burned_at = closed[-1][0].isoformat() if closed else None
    active = [v for v in per.values() if v["stake"] > 0]
    real = [v for v in active if v["result"] in ("W", "L", "P")]
    staked = sum(v["stake"] for v in real)
    profit = sum(v["pnl"] for v in real)
    opened = [v for v in active if not v["settled_at"]]
    summary = dict(
        strategy=s["key"], balance=round(bal, 2), profit=round(bal - START, 2), roi=round(bal / START - 1, 4),
        max_dd=round(mdd, 4), bets=len(real), wins=sum(v["result"] == "W" for v in real),
        losses=sum(v["result"] == "L" for v in real), pushes=sum(v["result"] == "P" for v in real),
        staked=round(staked, 2), roi_turnover=round(profit / staked, 4) if staked else None,
        open_bets=len(opened), open_stake=round(sum(v["stake"] for v in opened), 2),
        max_stake=round(max((v["stake"] for v in active), default=0), 2), worst_streak=worst,
        burned=burned_at is not None, burned_at=burned_at, _by_day=by_day)
    return summary, {i: dict(stake=v["stake"], pnl=v["pnl"], scaled=v["scaled"]) for i, v in per.items()}


def accounts(rows):
    """{cat: {accounts: [...], curves: {strategy: [[date, balance], ...]}}, stakes: {id: {strategy: {...}}}}"""
    out, stakes = {}, {}
    from .config import CAT_KEYS
    for cat in CAT_KEYS:
        R = [r for r in rows if r["category"] == cat]
        res = [simulate(R, s) for s in STRATEGIES]
        run_days = {_warsaw_date(r["created_at"]) for r in R if r.get("created_at")}
        days = sorted(run_days | {d for summ, _ in res for d in summ["_by_day"]})
        curves = {}
        for summ, per in res:
            pts, bal = [], START
            for d in days:
                bal = summ["_by_day"].get(d, bal)
                pts.append([d, bal])
            curves[summ["strategy"]] = pts
            summ.pop("_by_day")
            for i, v in per.items():
                stakes.setdefault(i, {})[summ["strategy"]] = v
        out[cat] = dict(accounts=[summ for summ, _ in res], curves=curves)
    return out, stakes


def meta():
    return dict(start_balance=START, min_bets=MIN_BETS_FOR_VERDICT,
                strategies=[{k: s.get(k) for k in ("key", "label", "color", "rule", "burn")} for s in STRATEGIES])
