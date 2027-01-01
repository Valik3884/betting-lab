"""Журнал прогнозів (data/journal.csv): лише доповнюється; закриття заповнює тільки поля результату.

Гроші рахує lab/bank.py: 4 стратегії × core/test, кожен рахунок $100, ставка — % від поточного балансу.
Поле stake_pct у журналі — довідкова ¼ Келлі у % (ROI за впевненістю й лігами рахується з нього; ROI не залежить від масштабу).
Статистика рахується ОКРЕМО для core і test; Brier — по всіх прогнозах з ймовірностями (BET і SKIP).
"""
import csv, json, os, datetime as dt
from .common import ROOT, utcnow, parse_utc, http_json, norm, save_json
from . import espn

JOURNAL = os.path.join(ROOT, "data", "journal.csv")
STATS = os.path.join(ROOT, "data", "stats.json")
FIELDS = ["id", "created_at", "category", "league", "sport", "competition", "start", "match", "espn_path", "espn_id",
          "decision", "skip_code", "skip_reason", "market", "pick", "market_key", "outcome_key", "totals_line",
          "p_pct", "baseline_p_pct", "fair_odds", "market_odds", "best_odds", "implied_pct", "edge_pct",
          "confidence", "data_quality", "stake_pct", "probs_json", "baseline_json", "market_novig_json",
          "names_json", "summary", "risk", "adjustment", "prompt_version", "model",
          "status", "score", "winner", "result", "pnl", "settled_at"]


def load():
    if not os.path.exists(JOURNAL):
        return []
    with open(JOURNAL, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _write(rows):
    os.makedirs(os.path.dirname(JOURNAL), exist_ok=True)
    tmp = JOURNAL + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, JOURNAL)


def ids():
    return {r["id"] for r in load()}


def _names(pkg):
    d = pkg["data"]
    return {k: (d.get(k) or {}).get(f) for k, f in (("home", "team"), ("away", "team"), ("team_a", "team"), ("team_b", "team"), ("player_a", "player"),
                                                    ("player_b", "player"), ("fighter_a", "fighter"), ("fighter_b", "fighter"))
            if (d.get(k) or {}).get(f)}


def _espn_ref(pkg):
    lg = pkg.get("league", "")
    eid = pkg["id"].split("-", 1)[1]
    from .config import LEAGUES
    cfg = next((l for l in LEAGUES if l["key"] == lg), {})
    path = cfg.get("espn") or (f"tennis/{cfg['tour']}" if cfg.get("tour") else "")
    return path, eid


def row_from(pkg, model, dec, model_name, prompt_version, mb):
    path, eid = _espn_ref(pkg)
    cand = dec.get("_candidate") or {}
    base = (pkg["data"].get("baseline_model") or {}).get("probabilities_pct")
    nv = {}
    if mb:
        for mk in ("h2h", "totals"):
            if (mb.get(mk) or {}).get("novig"):
                nv[mk] = mb[mk]["novig"]
    best = None
    if mb and cand:
        from .decide import _market_name
        nm = _market_name(cand["outcome"], pkg["sport"], mb, pkg)
        best = ((mb.get(cand["market"]) or {}).get("best") or {}).get(nm, {}).get("price")
    mc, ba = dec["market_comparison"], dec["blind_analysis"]
    return {
        "id": pkg["id"], "created_at": utcnow().isoformat(), "category": pkg.get("category", "core"),
        "league": pkg.get("league", ""), "sport": pkg["sport"], "competition": pkg["competition"], "start": pkg["start"],
        "match": pkg["match"], "espn_path": path, "espn_id": eid,
        "decision": dec["decision"], "skip_code": dec["skip_code"], "skip_reason": dec["skip_reason"] or "",
        "market": dec["market"] or "", "pick": dec["pick"] or "", "market_key": cand.get("market", ""),
        "outcome_key": cand.get("outcome", ""), "totals_line": (pkg.get("market_lines") or {}).get("totals_line") or "",
        "p_pct": ba["estimated_prob_pct"] or "", "fair_odds": ba["fair_odds"] or "",
        "baseline_p_pct": ((base or {}).get(cand.get("market"), {}) or {}).get(cand.get("outcome"), "") if cand else "",
        "market_odds": mc["market_odds"] or "", "best_odds": best or "", "implied_pct": mc["implied_market_prob_pct"] or "",
        "edge_pct": mc["edge_pct"] if mc["edge_pct"] is not None else "", "confidence": dec["confidence"],
        "data_quality": dec["data_quality_score"], "stake_pct": dec["suggested_stake_pct"],
        "probs_json": json.dumps(dec["_all_probs_pct"], ensure_ascii=False),
        "baseline_json": json.dumps(base, ensure_ascii=False) if base else "",
        "market_novig_json": json.dumps(nv, ensure_ascii=False) if nv else "",
        "names_json": json.dumps(_names(pkg), ensure_ascii=False),
        "summary": dec["summary"], "risk": ba["devils_advocate_risk"], "adjustment": model.get("adjustment_vs_baseline", ""),
        "prompt_version": prompt_version, "model": model_name,
        "status": "open", "score": "", "winner": "", "result": "", "pnl": "", "settled_at": ""}


def row_prefilter(s, pkg_like):
    """Матч, відсіяний кодом до моделі (без ймовірностей) — у журнал для повноти."""
    path, eid = _espn_ref(pkg_like)
    r = {k: "" for k in FIELDS}
    r.update(id=s["id"], created_at=utcnow().isoformat(), category=s["category"], league=pkg_like.get("league", ""),
             sport=pkg_like["sport"], competition=pkg_like["competition"], start=pkg_like["start"], match=s["match"],
             espn_path=path, espn_id=eid, decision="SKIP", skip_code=s["code"], skip_reason=s["reason"],
             stake_pct=0, status="open", prompt_version="prefilter")
    return r


def append(new_rows):
    rows = load()
    have = {r["id"] for r in rows}
    add = [r for r in new_rows if r["id"] not in have]
    _write(rows + add)
    return len(add)


# ---------------- закриття ----------------
def _team_result(path, eid, start):
    t = parse_utc(start)
    for day in {(t + dt.timedelta(days=k)).strftime("%Y%m%d") for k in (-1, 0, 1)}:
        d = http_json(f"https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={day}", ttl=1800)
        for ev in d.get("events", []):
            if ev["id"] != eid:
                continue
            c = ev["competitions"][0]
            st = c["status"]["type"]
            if st.get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED"):
                return {"void": True}
            if not st.get("completed"):
                return None
            h = next(x for x in c["competitors"] if x["homeAway"] == "home")
            a = next(x for x in c["competitors"] if x["homeAway"] == "away")
            return {"home": float(h["score"]), "away": float(a["score"])}
    return None


def _tennis_result(path, eid):
    tour = path.split("/")[1]
    _, done = espn.tennis_window(tour, days_back=4, days_fwd=0)
    m = next((x for x in done if x["id"] == eid), None)
    return {"winner": m["winner"], "score": m.get("score", "")} if m else None


def _mma_result(eid, start):
    t = parse_utc(start)
    for day in {(t + dt.timedelta(days=k)).strftime("%Y%m%d") for k in (-1, 0, 1)}:
        d = http_json(f"https://site.api.espn.com/apis/site/v2/sports/mma/ufc/scoreboard?dates={day}", ttl=1800)
        for ev in d.get("events", []):
            for c in ev.get("competitions", []):
                if c["id"] == eid and c.get("status", {}).get("type", {}).get("completed"):
                    w = next((p for p in c["competitors"] if p.get("winner")), None)
                    return {"winner": w["athlete"]["displayName"]} if w else {"void": True}
    return None


def occurred(row, market, outcome, res):
    """Чи стався вихід: True/False, або None (повернення/нема даних)."""
    if res.get("void"):
        return None
    if "home" in res:
        h, a = res["home"], res["away"]
        if market == "totals":
            line = float(row["totals_line"])
            return None if h + a == line else ((h + a > line) if outcome == "over" else (h + a < line))
        return {"home": h > a, "away": a > h, "draw": h == a}.get(outcome)
    names = json.loads(row["names_json"] or "{}")
    if market == "h2h" and outcome in names:
        return norm(names[outcome]) == norm(res["winner"]) or norm(res["winner"]) in norm(names[outcome])
    return None


def settle(grace_hours=3):
    rows, now, n = load(), utcnow(), 0
    for r in rows:
        if r["status"] != "open" or parse_utc(r["start"]) > now - dt.timedelta(hours=grace_hours):
            continue
        try:
            if r["sport"] == "Esports":
                from .config import LEAGUES
                from . import esports
                cfg = next(l for l in LEAGUES if l["key"] == r["league"])
                res = esports.result(r["espn_id"], cfg["winner_market"], json.loads(r["names_json"] or "{}"))
            elif r["sport"] == "Tennis":
                res = _tennis_result(r["espn_path"], r["espn_id"])
            elif r["sport"] == "MMA":
                res = _mma_result(r["espn_id"], r["start"])
            else:
                res = _team_result(r["espn_path"], r["espn_id"], r["start"])
        except Exception as e:
            print("  закриття не вдалось:", r["id"], e)
            continue
        if res is None:
            if parse_utc(r["start"]) < now - dt.timedelta(days=4):
                res = {"void": True}  # результату так і не з'явилось
            else:
                continue
        r["status"], r["settled_at"] = "settled", now.isoformat()
        r["score"] = f'{int(res["home"])}-{int(res["away"])}' if "home" in res else res.get("score", "")
        r["winner"] = res.get("winner", "")
        if res.get("void"):
            r["result"], r["pnl"] = "V", "0"
        elif r["decision"] == "BET":
            o = occurred(r, r["market_key"], r["outcome_key"], res)
            stake, odds = float(r["stake_pct"]), float(r["market_odds"])
            r["result"] = "P" if o is None else ("W" if o else "L")
            r["pnl"] = f'{0 if o is None else (stake * (odds - 1) if o else -stake):.3f}'
        else:
            r["result"], r["pnl"] = "-", "0"
        r["_res"] = json.dumps(res)
        n += 1
    for r in rows:
        r.pop("_res", None)
    _write(rows)
    return n


# ---------------- статистика ----------------
def _result_dict(r):
    sc = r["score"]
    if r["sport"] in ("Tennis", "MMA", "Esports"):
        return {"winner": r["winner"]} if r["winner"] else None
    try:
        h, a = sc.split("-")
        return {"home": float(h), "away": float(a)}
    except ValueError:
        return None


def _brier(rows, field):
    """Brier для h2h (сума по виходах) і totals (бінарний) — для ймовірностей з поля field."""
    out = {"h2h": [], "totals": []}
    for r in rows:
        if not r[field] or r["result"] in ("V", ""):
            continue
        res = _result_dict(r)
        if not res:
            continue
        probs = json.loads(r[field])
        for mk in ("h2h", "totals"):
            p = probs.get(mk)
            if not p:
                continue
            # market_novig_json має ключі-назви (команди/Over) — переводимо в ключі виходів
            if field == "market_novig_json":
                names = json.loads(r["names_json"] or "{}")
                conv = {}
                for k, v in p.items():
                    key = next((o for o, n in names.items() if norm(n) == norm(k)), None) or \
                        {"Draw": "draw", "Over": "over", "Under": "under"}.get(k)
                    if key:
                        conv[key] = v * 100
                p = conv
            occ = {k: occurred(r, mk, k, res) for k in p}
            if any(v is None for v in occ.values()) or not p:
                continue
            s = sum(p.values()) or 1
            b = sum((v / s - (1 if occ[k] else 0)) ** 2 for k, v in p.items())
            out[mk].append(b / 2 if mk == "totals" else b)  # тотал — класичний бінарний Brier (0.25 = монетка)
    return {k: (round(sum(v) / len(v), 4), len(v)) if v else (None, 0) for k, v in out.items()}


def _bets(rows):
    b = [r for r in rows if r["decision"] == "BET" and r["result"] in ("W", "L", "P")]
    st = sum(float(r["stake_pct"]) for r in b)
    pr = sum(float(r["pnl"]) for r in b)
    return dict(n=len(b), wins=sum(r["result"] == "W" for r in b), losses=sum(r["result"] == "L" for r in b),
                pushes=sum(r["result"] == "P" for r in b), staked=round(st, 2), profit=round(pr, 2),
                roi_pct=round(pr / st * 100, 2) if st else None,
                avg_odds=round(sum(float(r["market_odds"]) for r in b) / len(b), 2) if b else None,
                hit_rate_pct=round(sum(r["result"] == "W" for r in b) / len(b) * 100, 1) if b else None)


def stats():
    rows = load()
    from . import bank
    acc, _ = bank.accounts(rows)
    out = {"updated_at": utcnow().isoformat(), "bank_start": bank.START, "categories": {}, **bank.meta()}
    from .config import CAT_KEYS
    for cat in CAT_KEYS:
        R = [r for r in rows if r["category"] == cat]
        settled = [r for r in R if r["status"] == "settled"]
        conf = lambda lo, hi: [r for r in settled if r["confidence"] and lo <= int(r["confidence"]) <= hi]
        out["categories"][cat] = dict(
            total=len(R), open=sum(r["status"] == "open" for r in R),
            open_bets=sum(r["status"] == "open" and r["decision"] == "BET" for r in R),
            bets=_bets(settled), bets_conf_5_6=_bets(conf(5, 6)), bets_conf_7_10=_bets(conf(7, 10)),
            brier=dict(model=_brier(settled, "probs_json"), baseline=_brier(settled, "baseline_json"),
                       market=_brier(settled, "market_novig_json")),
            # чесне порівняння: лише матчі, де є всі три (ШІ, база, ринок)
            brier_same=(lambda S: dict(n=len(S), model=_brier(S, "probs_json"), baseline=_brier(S, "baseline_json"),
                                       market=_brier(S, "market_novig_json")))(
                [r for r in settled if r["probs_json"] and r["baseline_json"] and r["market_novig_json"]]),
            skip_codes={c: sum(r["skip_code"] == c for r in R) for c in sorted({r["skip_code"] for r in R if r["decision"] == "SKIP"})},
            accounts=acc[cat]["accounts"], curves=acc[cat]["curves"],
            by_league={lg: _bets([r for r in settled if r["league"] == lg]) for lg in sorted({r["league"] for r in R})})
    save_json(STATS, out)
    return out
