"""Базова математична модель (рахує код ДО виклику ШІ). ШІ лише коригує її з поясненням.

Футбол: Пуассон + поправка Діксона–Коулза; сила атаки/захисту = 50% голи + 50% удари в площину × конверсія,
        зі стягуванням до середнього ліги (мала вибірка — регресія до середнього).
NHL:    Пуассон за голами (сезон + 10 ігор), нічия в основний час → овертайм/буліти.
NBA:    нормальний розподіл різниці й суми очок з рейтингів атаки/захисту і темпу.
Теніс:  Elo (50% на покритті + 50% загальний).
"""
import math

FB_LEAGUE_GOALS = 1.38      # середні голи команди за матч у топ-лігах
FB_SOT_CONV = 0.31          # голів на удар у площину
FB_SHRINK = 0.35            # частка середнього ліги при 6 матчах
FB_HOME, FB_AWAY = 1.10, 0.91
DC_RHO = -0.08              # Діксон–Коулз: корекція низьких рахунків (більше нічиїх 0-0/1-1)
NHL_LEAGUE_GOALS = 3.05
NHL_HOME = 1.03
NBA_HOME_PTS = 1.6
NBA_SD_MARGIN, NBA_SD_TOTAL = 12.5, 18.0
# NCAAB: сильніший домашній фактор, більший розкид (KenPom: ~3.0–3.5 очка дому, σ різниці ~11, σ суми ~16)
NCAA_HOME_PTS, NCAA_SD_MARGIN, NCAA_SD_TOTAL = 3.2, 11.0, 16.0
NCAAW_HOME_PTS, NCAAW_SD_MARGIN, NCAAW_SD_TOTAL = 3.0, 12.5, 15.0
NBL_HOME_PTS, NBL_SD_MARGIN, NBL_SD_TOTAL = 2.5, 12.0, 17.0


def _pois(k, lam):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def _grid(lh, la, n=11, rho=0.0):
    g = [[_pois(i, lh) * _pois(j, la) for j in range(n)] for i in range(n)]
    if rho:
        g[0][0] *= 1 - lh * la * rho
        g[0][1] *= 1 + lh * rho
        g[1][0] *= 1 + la * rho
        g[1][1] *= 1 - rho
        s = sum(map(sum, g))
        g = [[x / s for x in r] for r in g]
    return g


def _pct(x):
    return round(100 * x, 1)


def _phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def football(data, line):
    h, a = data["home"]["last6"], data["away"]["last6"]
    need = ("goals_for", "goals_against", "shots_on_target_for", "shots_on_target_against")
    if any(h.get(k) is None for k in need) or any(a.get(k) is None for k in need):
        return None

    def strength(gf, sot):
        raw = 0.5 * gf + 0.5 * sot * FB_SOT_CONV
        return (1 - FB_SHRINK) * raw + FB_SHRINK * FB_LEAGUE_GOALS
    att_h, def_h = strength(h["goals_for"], h["shots_on_target_for"]), strength(h["goals_against"], h["shots_on_target_against"])
    att_a, def_a = strength(a["goals_for"], a["shots_on_target_for"]), strength(a["goals_against"], a["shots_on_target_against"])
    lh = att_h * def_a / FB_LEAGUE_GOALS * FB_HOME
    la = att_a * def_h / FB_LEAGUE_GOALS * FB_AWAY
    g = _grid(lh, la, rho=DC_RHO)
    ph = sum(g[i][j] for i in range(11) for j in range(11) if i > j)
    pd = sum(g[i][i] for i in range(11))
    out = {"method": "Poisson + Dixon-Coles (голи 50% + удари в площину 50%, стягування до середнього ліги)",
           "expected_goals": {"home": round(lh, 2), "away": round(la, 2)},
           "probabilities_pct": {"h2h": {"home": _pct(ph), "draw": _pct(pd), "away": _pct(1 - ph - pd)}}}
    if line is not None:
        po = sum(g[i][j] for i in range(11) for j in range(11) if i + j > line)
        out["probabilities_pct"]["totals"] = {"over": _pct(po), "under": _pct(1 - po)}
    return out


def hockey(data, line):
    def rate(side, k_season, k_last):
        s, l = data[side]["season"].get(k_season), data[side]["last10"].get(k_last)
        vals = [v for v in (s, l) if v is not None]
        if not vals:
            return None
        raw = (0.6 * s + 0.4 * l) if (s is not None and l is not None) else vals[0]
        return 0.6 * raw + 0.4 * NHL_LEAGUE_GOALS  # хокей дуже шумний — сильна регресія
    gf_h, ga_h = rate("home", "goals_per_game", "goals_for"), rate("home", "goals_against_per_game", "goals_against")
    gf_a, ga_a = rate("away", "goals_per_game", "goals_for"), rate("away", "goals_against_per_game", "goals_against")
    if None in (gf_h, ga_h, gf_a, ga_a):
        return None
    reg = 0.93  # частка голів в основний час
    lh = gf_h * ga_a / NHL_LEAGUE_GOALS * NHL_HOME * reg
    la = gf_a * ga_h / NHL_LEAGUE_GOALS / NHL_HOME * reg
    g = _grid(lh, la, n=13)
    ph = sum(g[i][j] for i in range(13) for j in range(13) if i > j)
    pt = sum(g[i][i] for i in range(13))
    out = {"method": "Poisson за голами (60% сезон + 40% останні 10, стягування 40% до середнього); нічия → ОТ/буліти 52/48 на користь господарів",
           "expected_goals_regulation": {"home": round(lh, 2), "away": round(la, 2)},
           "probabilities_pct": {"h2h": {"home": _pct(ph + 0.52 * pt), "away": _pct(1 - ph - 0.52 * pt)}}}
    if line is not None:  # при нічиїй в основний час фінальний рахунок +1 гол
        po = sum(g[i][j] for i in range(13) for j in range(13) if (i + j + (1 if i == j else 0)) > line)
        out["probabilities_pct"]["totals"] = {"over": _pct(po), "under": _pct(1 - po)}
    return out


def _basketball_points(data, line):
    """NBL: лише набрані/пропущені очки за сезон (статистики темпу немає) + форма 20%."""
    h, a = data["home"], data["away"]
    sh, sa = h["season"], a["season"]
    if None in (sh.get("ppg"), sh.get("opp_ppg"), sa.get("ppg"), sa.get("opp_ppg")) or min(h["games_played"], a["games_played"]) < 5:
        return None
    ph = (sh["ppg"] + sa["opp_ppg"]) / 2 + NBL_HOME_PTS / 2
    pa = (sa["ppg"] + sh["opp_ppg"]) / 2 - NBL_HOME_PTS / 2
    margin = 0.8 * (ph - pa) + 0.2 * ((h["last10"].get("avg_margin") or 0) - (a["last10"].get("avg_margin") or 0)) / 2
    total = ph + pa
    p_home = _phi(margin / NBL_SD_MARGIN)
    out = {"method": f"Нормальна модель (NBL): очки за/проти за сезон, +{NBL_HOME_PTS} дому, форма 20%",
           "expected": {"margin_home": round(margin, 1), "total": round(total, 1)},
           "probabilities_pct": {"h2h": {"home": _pct(p_home), "away": _pct(1 - p_home)}}}
    if line is not None:
        po = 1 - _phi((line - total) / NBL_SD_TOTAL)
        out["probabilities_pct"]["totals"] = {"over": _pct(po), "under": _pct(1 - po)}
    return out


def basketball(data, line):
    if data.get("level") == "nbl":
        return _basketball_points(data, line)
    h, a = data["home"], data["away"]
    sh, sa = h["season"], a["season"]
    if None in (sh.get("ortg_est"), sh.get("drtg_est"), sa.get("ortg_est"), sa.get("drtg_est"), sh.get("pace_est"), sa.get("pace_est")):
        return None
    lvl = data.get("level", "nba")
    ncaa = lvl in ("ncaa", "ncaaw")
    home_pts, sd_m, sd_t = {"ncaa": (NCAA_HOME_PTS, NCAA_SD_MARGIN, NCAA_SD_TOTAL),
                            "ncaaw": (NCAAW_HOME_PTS, NCAAW_SD_MARGIN, NCAAW_SD_TOTAL)}.get(
        lvl, (NBA_HOME_PTS, NBA_SD_MARGIN, NBA_SD_TOTAL))
    pace = (sh["pace_est"] + sa["pace_est"]) / 2
    ph_pts = pace * (sh["ortg_est"] + sa["drtg_est"]) / 200 + home_pts / 2
    pa_pts = pace * (sa["ortg_est"] + sh["drtg_est"]) / 200 - home_pts / 2
    margin = ph_pts - pa_pts
    lm_h, lm_a = (h["last10"].get("avg_margin") or 0), (a["last10"].get("avg_margin") or 0)
    margin = 0.8 * margin + 0.2 * (lm_h - lm_a) / 2  # форма — з малою вагою (регресія)
    for side, adj in (("home", -1), ("away", 1)):
        if data[side].get("back_to_back"):
            margin += adj * 1.5
    total = ph_pts + pa_pts
    p_home = _phi(margin / sd_m)
    out = {"method": (f"Нормальна модель{' (' + lvl.upper() + ')' if ncaa else ''}: очки з рейтингів атаки/захисту і темпу, "
                      f"+{home_pts} дому, форма 20%, back-to-back −1.5"),
           "expected": {"margin_home": round(margin, 1), "total": round(total, 1)},
           "probabilities_pct": {"h2h": {"home": _pct(p_home), "away": _pct(1 - p_home)}}}
    if line is not None:
        po = 1 - _phi((line - total) / sd_t)
        out["probabilities_pct"]["totals"] = {"over": _pct(po), "under": _pct(1 - po)}
    return out


def tennis(data):
    ea, eb = data["player_a"].get("elo"), data["player_b"].get("elo")
    if not ea or not eb:
        return None

    def blend(e, s):
        return 0.5 * e["elo"] + 0.5 * (e.get(s.lower()) or e["elo"]) if s else e["elo"]
    ra, rb = blend(ea, data.get("surface")), blend(eb, data.get("surface"))
    pa = 1 / (1 + 10 ** ((rb - ra) / 400))
    return {"method": "Elo (50% на покритті + 50% загальний)", "elo_used": {"player_a": round(ra), "player_b": round(rb)},
            "probabilities_pct": {"h2h": {"player_a": _pct(pa), "player_b": _pct(1 - pa)}}}


def compute(sport, data, line):
    try:
        if sport == "Football":
            return football(data, line)
        if sport == "Hockey":
            return hockey(data, line)
        if sport == "Basketball":
            return basketball(data, line)
        if sport == "Tennis":
            return tennis(data)
    except (KeyError, TypeError, ZeroDivisionError, ValueError):
        return None
    return None
