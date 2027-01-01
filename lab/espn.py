"""ESPN (безкоштовно, без ключа): розклад, форма, статистика команд, травми NBA, теніс."""
import datetime as dt
from .common import http_json, parse_utc, utcnow

BASE = "https://site.api.espn.com/apis/site/v2/sports"
SOCCER = {"soccer_epl": ("eng.1", "АПЛ"), "soccer_spain_la_liga": ("esp.1", "Ла Ліга"),
          "soccer_italy_serie_a": ("ita.1", "Серія A"), "soccer_germany_bundesliga": ("ger.1", "Бундесліга"),
          "soccer_france_ligue_one": ("fra.1", "Ліга 1")}


def _days(start, end):
    d = start.date()
    while d <= end.date():
        yield d.strftime("%Y%m%d")
        d += dt.timedelta(days=1)


def _score(c):
    s = c.get("score")
    if isinstance(s, dict):
        s = s.get("value", s.get("displayValue"))
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


# ---------------- розклад ----------------
def fixtures(path, start, end, include_completed=False):
    """Матчі з початком у [start, end). path: 'basketball/nba' або 'soccer/eng.1'."""
    out, seen = [], set()
    for day in _days(start, end):
        d = http_json(f"{BASE}/{path}/scoreboard?dates={day}", ttl=1800)
        for ev in d.get("events", []):
            t = parse_utc(ev["date"])
            c = ev["competitions"][0]
            if ev["id"] in seen or not (start <= t < end) or (c["status"]["type"].get("completed") and not include_completed):
                continue
            seen.add(ev["id"])
            home = next(x for x in c["competitors"] if x["homeAway"] == "home")
            away = next(x for x in c["competitors"] if x["homeAway"] == "away")
            out.append(dict(espn_id=ev["id"], start=t.isoformat(), home=home["team"]["displayName"],
                            away=away["team"]["displayName"], home_id=home["team"]["id"], away_id=away["team"]["id"],
                            home_records={r["name"]: r.get("summary") for r in home.get("records", [])},
                            away_records={r["name"]: r.get("summary") for r in away.get("records", [])},
                            home_score=_score(home), away_score=_score(away)))
    return out


def team_results(path, team_id, before):
    """Завершені матчі команди до моменту before, від старих до нових."""
    d = http_json(f"{BASE}/{path}/teams/{team_id}/schedule", ttl=3 * 3600)
    res = []
    for ev in d.get("events", []):
        c = ev["competitions"][0]
        if not c["status"]["type"].get("completed"):
            continue
        t = parse_utc(ev["date"])
        if t >= before:
            continue
        me = next((x for x in c["competitors"] if str(x["team"]["id"]) == str(team_id)), None)
        op = next((x for x in c["competitors"] if str(x["team"]["id"]) != str(team_id)), None)
        if not me or not op or _score(me) is None:
            continue
        res.append(dict(date=t.date().isoformat(), event_id=ev["id"], home=me["homeAway"] == "home",
                        opponent=op["team"]["displayName"], gf=_score(me), ga=_score(op)))
    res.sort(key=lambda r: r["date"])
    return res


# ---------------- NBA ----------------
def nba_team_stats(team_id, path="basketball/nba"):
    d = http_json(f"{BASE}/{path}/teams/{team_id}/statistics", ttl=6 * 3600)
    cats = d.get("results", {}).get("stats", {}).get("categories", [])
    v = {}
    for c in cats:
        for s in c.get("stats", []):
            try:
                v[s["name"]] = float(s["value"])
            except (KeyError, TypeError, ValueError):
                pass
    return v


def nba_injuries():
    d = http_json(f"{BASE}/basketball/nba/injuries", ttl=2 * 3600)
    out = {}
    for t in d.get("injuries", []):
        name = t.get("displayName") or t.get("team", {}).get("displayName")
        out[name] = [dict(player=i.get("athlete", {}).get("displayName"), status=i.get("status"),
                          detail=(i.get("shortComment") or "")[:140]) for i in t.get("injuries", [])]
    return out


def nba_package(fx, injuries, path="basketball/nba", level="nba"):
    """NBA і NCAAB (той самий формат ESPN). level потрапляє в пакет: базова модель і ШІ знають, що це за ліга."""
    start = parse_utc(fx["start"])
    pkg, gaps = {}, []
    notes = {
        "ncaa": "NCAA (студентський баскетбол США): матч 40 хв (2×20), домашній фактор сильніший, ніж у NBA "
                "(≈3 очки), склад і рівень суперників сильно різняться; звіту про травми немає.",
        "ncaaw": "NCAA жінки (студентський баскетбол США): матч 40 хв (4×10), домашній фактор ≈3 очки, різниця в класі "
                 "команд велика — розгромні рахунки часті; звіту про травми немає.",
        "nbl": "NBL (Австралія): матч 40 хв (4×10), домашній фактор ≈2.5 очка; у пакеті лише результати матчів "
               "(без статистики кидків і темпу) і без звіту про травми — оцінка має бути обережнішою.",
    }
    if level in notes:
        pkg["league_note"] = notes[level]
    for side in ("home", "away"):
        tid = fx[f"{side}_id"]
        games = team_results(path, tid, start)
        st = {} if level == "nbl" else nba_team_stats(tid, path)
        last10 = games[-10:]
        if len(games) < 5:
            gaps.append(f"{fx[side]}: менше 5 зіграних матчів")
        # оцінка володінь за сезон: FGA - OREB + TOV + 0.44*FTA
        poss = None
        if all(k in st for k in ("avgFieldGoalsAttempted", "avgOffensiveRebounds", "avgTurnovers", "avgFreeThrowsAttempted")):
            poss = st["avgFieldGoalsAttempted"] - st["avgOffensiveRebounds"] + st["avgTurnovers"] + 0.44 * st["avgFreeThrowsAttempted"]
        ppg = (sum(g["gf"] for g in games) / len(games)) if games else None
        oppg = (sum(g["ga"] for g in games) / len(games)) if games else None
        rest = (start.date() - dt.date.fromisoformat(games[-1]["date"])).days if games else None
        pkg[side] = dict(
            team=fx[side], record=fx[f"{side}_records"], games_played=len(games),
            season=dict(ppg=_r(ppg), opp_ppg=_r(oppg), pace_est=_r(poss),
                        ortg_est=_r(ppg / poss * 100) if ppg and poss else None,
                        drtg_est=_r(oppg / poss * 100) if oppg and poss else None),
            last10=dict(n=len(last10), wins=sum(g["gf"] > g["ga"] for g in last10),
                        avg_margin=_r(sum(g["gf"] - g["ga"] for g in last10) / len(last10)) if last10 else None,
                        avg_total=_r(sum(g["gf"] + g["ga"] for g in last10) / len(last10)) if last10 else None,
                        games=[f'{g["date"]} {"vs" if g["home"] else "@"} {g["opponent"]} {int(g["gf"])}-{int(g["ga"])}' for g in last10]),
            rest_days=rest, back_to_back=rest == 1,
            injuries=injuries.get(fx[side], []))
    if not injuries:
        gaps.append("звіт про травми недоступний")
    pkg["level"] = level
    return pkg, gaps


# ---------------- футбол ----------------
def soccer_match_stats(league, event_id):
    d = http_json(f"{BASE}/soccer/{league}/summary?event={event_id}", ttl=30 * 86400)
    out = {}
    for tm in d.get("boxscore", {}).get("teams", []):
        out[tm["team"]["displayName"]] = {s["name"]: s.get("displayValue") for s in tm.get("statistics", [])}
    return out


def soccer_standings(league):
    d = http_json(f"https://site.api.espn.com/apis/v2/sports/soccer/{league}/standings", ttl=6 * 3600)
    table = {}
    for ch in d.get("children", []):
        for e in ch.get("standings", {}).get("entries", []):
            st = {s["name"]: s.get("value") for s in e.get("stats", [])}
            table[e["team"]["displayName"]] = dict(rank=st.get("rank"), points=st.get("points"),
                                                   played=st.get("gamesPlayed"), gd=st.get("pointDifferential"))
    return table


def soccer_package(league, fx, table):
    start = parse_utc(fx["start"])
    pkg, gaps = {}, ["xG/xGA недоступні (немає безкоштовного джерела) — використано удари в площину",
                     "склади і травми футболістів недоступні"]
    for side in ("home", "away"):
        games = team_results(f"soccer/{league}", fx[f"{side}_id"], start)
        last = games[-6:]
        if len(games) < 5:
            gaps.append(f"{fx[side]}: менше 5 зіграних матчів")
        rows = []
        sot_f = sot_a = sh_f = sh_a = n = 0
        for g in last:
            st = soccer_match_stats(league, g["event_id"])
            me = next((v for k, v in st.items() if k == fx[side]), None)
            op = next((v for k, v in st.items() if k != fx[side]), None)
            line = f'{g["date"]} {"vs" if g["home"] else "@"} {g["opponent"]} {int(g["gf"])}-{int(g["ga"])}'
            if me and op:
                try:
                    a, b = int(me.get("shotsOnTarget", 0)), int(op.get("shotsOnTarget", 0))
                    c, d = int(me.get("totalShots", 0)), int(op.get("totalShots", 0))
                    sot_f, sot_a, sh_f, sh_a, n = sot_f + a, sot_a + b, sh_f + c, sh_a + d, n + 1
                    line += f" | удари {c}-{d}, у площину {a}-{b}, володіння {me.get('possessionPct')}%"
                except ValueError:
                    pass
            rows.append(line)
        rest = (start.date() - dt.date.fromisoformat(games[-1]["date"])).days if games else None
        pkg[side] = dict(team=fx[side], table=table.get(fx[side]), matches_played=len(games),
                         last6=dict(n=len(last), w=sum(g["gf"] > g["ga"] for g in last), d=sum(g["gf"] == g["ga"] for g in last),
                                    l=sum(g["gf"] < g["ga"] for g in last),
                                    goals_for=_r(sum(g["gf"] for g in last) / len(last)) if last else None,
                                    goals_against=_r(sum(g["ga"] for g in last) / len(last)) if last else None,
                                    shots_on_target_for=_r(sot_f / n) if n else None,
                                    shots_on_target_against=_r(sot_a / n) if n else None,
                                    shots_for=_r(sh_f / n) if n else None, shots_against=_r(sh_a / n) if n else None,
                                    matches=rows),
                         rest_days=rest)
    return pkg, gaps


# ---------------- теніс ----------------
def tennis_window(tour, days_back, days_fwd):
    """Повертає (майбутні матчі, завершені матчі за days_back днів) для tour='atp'|'wta'."""
    now = utcnow()
    upcoming, done, seen = [], [], set()
    for day in _days(now - dt.timedelta(days=days_back), now + dt.timedelta(days=days_fwd)):
        d = http_json(f"{BASE}/tennis/{tour}/scoreboard?dates={day}", ttl=1800)
        for ev in d.get("events", []):
            tour_name = ev.get("name", "")
            for gr in ev.get("groupings", []):
                if "Singles" not in (gr.get("grouping", {}).get("displayName") or "Singles"):
                    continue
                for c in gr.get("competitions", []):
                    if c["id"] in seen:
                        continue
                    seen.add(c["id"])
                    ps = c.get("competitors", [])
                    if len(ps) != 2:
                        continue
                    names = [p.get("athlete", {}).get("displayName") for p in ps]
                    if not all(names):
                        continue
                    t = parse_utc(c.get("date") or c.get("startDate") or ev["date"])
                    rec = dict(id=c["id"], tournament=tour_name, start=t.isoformat(), a=names[0], b=names[1],
                               round=(c.get("round") or {}).get("displayName"))
                    if c["status"]["type"].get("completed"):
                        win = next((p for p in ps if p.get("winner")), None)
                        if win:
                            rec["winner"] = win["athlete"]["displayName"]
                            rec["score"] = " ".join(
                                "-".join(str(int(x["linescores"][i]["value"])) for x in ps)
                                for i in range(min(len(ps[0].get("linescores", [])), len(ps[1].get("linescores", [])))))
                            done.append(rec)
                    elif t > now:
                        upcoming.append(rec)
    return upcoming, done


def _r(x, n=1):
    return None if x is None else round(x, n)


# ---------------- NHL ----------------
def nhl_team_stats(team_id):
    d = http_json(f"{BASE}/hockey/nhl/teams/{team_id}/statistics", ttl=6 * 3600)
    v = {}
    for c in d.get("results", {}).get("stats", {}).get("categories", []):
        for s in c.get("stats", []):
            try:
                v[s["name"]] = float(s["value"])
            except (KeyError, TypeError, ValueError):
                pass
    return v


def nhl_injuries():
    d = http_json(f"{BASE}/hockey/nhl/injuries", ttl=2 * 3600)
    return {t.get("displayName"): [dict(player=i.get("athlete", {}).get("displayName"), status=i.get("status"),
                                        detail=(i.get("shortComment") or "")[:140]) for i in t.get("injuries", [])]
            for t in d.get("injuries", [])}


def nhl_package(fx, injuries):
    start = parse_utc(fx["start"])
    pkg, gaps = {}, ["xG/Corsi недоступні; статус воротарів-стартерів невідомий"]
    for side in ("home", "away"):
        games = team_results("hockey/nhl", fx[f"{side}_id"], start)
        st = nhl_team_stats(fx[f"{side}_id"])
        last10 = games[-10:]
        if len(games) < 5:
            gaps.append(f"{fx[side]}: менше 5 зіграних матчів")
        gp = st.get("games") or len(games) or None
        rest = (start.date() - dt.date.fromisoformat(games[-1]["date"])).days if games else None
        pkg[side] = dict(
            team=fx[side], record=fx[f"{side}_records"], games_played=len(games),
            season=dict(goals_per_game=_r(st["goals"] / gp, 2) if gp and "goals" in st else None,
                        goals_against_per_game=_r(st.get("avgGoalsAgainst"), 2),
                        save_pct=_r(st.get("savePct"), 3),
                        shots_against_per_game=_r(st["shotsAgainst"] / gp, 1) if gp and "shotsAgainst" in st else None,
                        power_play_goals=st.get("powerPlayGoals")),
            last10=dict(n=len(last10), wins=sum(g["gf"] > g["ga"] for g in last10),
                        goals_for=_r(sum(g["gf"] for g in last10) / len(last10), 2) if last10 else None,
                        goals_against=_r(sum(g["ga"] for g in last10) / len(last10), 2) if last10 else None,
                        games=[f'{g["date"]} {"vs" if g["home"] else "@"} {g["opponent"]} {int(g["gf"])}-{int(g["ga"])}' for g in last10]),
            rest_days=rest, back_to_back=rest == 1, injuries=injuries.get(fx[side], []))
    return pkg, gaps


# ---------------- MMA (UFC) ----------------
def mma_fights(start, end):
    out = []
    for day in _days(start, end):
        d = http_json(f"{BASE}/mma/ufc/scoreboard?dates={day}", ttl=3600)
        for ev in d.get("events", []):
            for c in ev.get("competitions", []):
                t = parse_utc(c.get("date") or ev["date"])
                if not (start <= t < end) or c.get("status", {}).get("type", {}).get("completed"):
                    continue
                ps = c.get("competitors", [])
                if len(ps) != 2:
                    continue
                f = [dict(name=p.get("athlete", {}).get("displayName"),
                          record=next((r.get("summary") for r in p.get("records", []) if r.get("type") == "total"), None))
                     for p in ps]
                if not all(x["name"] for x in f):
                    continue
                out.append(dict(id=c["id"], event=ev.get("name"), start=t.isoformat(), a=f[0], b=f[1],
                                weight_class=(c.get("type") or {}).get("abbreviation"),
                                rounds=(c.get("format") or {}).get("regulation", {}).get("periods")))
    return out


def mma_package(fight):
    gaps = ["немає статистики ударів/тейкдаунів, віку, розмаху рук і історії суперників — лише рекорди"]
    pkg = {}
    for side, f in (("fighter_a", fight["a"]), ("fighter_b", fight["b"])):
        w = l = d = 0
        try:
            w, l, d = (int(x) for x in (f["record"] or "").split("-")[:3])
        except ValueError:
            pass
        if w + l + d < 5:
            gaps.append(f"{f['name']}: менше 5 професійних боїв (лише {w + l + d})")
        pkg[side] = dict(fighter=f["name"], record=f["record"], pro_fights=w + l + d)
    pkg.update(event=fight["event"], weight_class=fight["weight_class"], scheduled_rounds=fight["rounds"])
    return pkg, gaps
