"""Конфіг ліг. category: core — головний фокус; test і test2 — окремі рахунки й статистика, без змішування.
test2 — нові види спорту (з 31.12.2026): NCAAB, NCAAW, NBL; далі кіберспорт і MLB.

enabled=False вимикає лігу повністю. Кредити The Odds API: ціна виклику = кількість маркетів (регіон один — eu).
Порядок списку = пріоритет: при наближенні до ліміту кредитів першими відпадають test-ліги.
"""

LEAGUES = [
    # ---------------- CORE ----------------
    dict(key="nba", category="core", sport="Basketball", competition="NBA", espn="basketball/nba",
         odds="basketball_nba", markets="h2h,totals", enabled=True),
    dict(key="epl", category="core", sport="Football", competition="АПЛ", espn="soccer/eng.1",
         odds="soccer_epl", markets="h2h,totals", fd="E0", enabled=True),
    dict(key="laliga", category="core", sport="Football", competition="Ла Ліга", espn="soccer/esp.1",
         odds="soccer_spain_la_liga", markets="h2h,totals", fd="SP1", enabled=True),
    dict(key="seriea", category="core", sport="Football", competition="Серія A", espn="soccer/ita.1",
         odds="soccer_italy_serie_a", markets="h2h,totals", fd="I1", enabled=True),
    dict(key="ligue1", category="core", sport="Football", competition="Ліга 1", espn="soccer/fra.1",
         odds="soccer_france_ligue_one", markets="h2h,totals", fd="F1", enabled=True),
    dict(key="atp", category="core", sport="Tennis", competition="ATP", tour="atp",
         odds_prefix="tennis_atp", markets="h2h", enabled=True),
    dict(key="wta", category="core", sport="Tennis", competition="WTA", tour="wta",
         odds_prefix="tennis_wta", markets="h2h", enabled=True),
    # ---------------- TEST ----------------
    dict(key="bundesliga", category="test", sport="Football", competition="Бундесліга", espn="soccer/ger.1",
         odds="soccer_germany_bundesliga", markets="h2h,totals", fd="D1", enabled=True),
    dict(key="nhl", category="test", sport="Hockey", competition="NHL", espn="hockey/nhl",
         odds="icehockey_nhl", markets="h2h,totals", enabled=True),
    dict(key="mma", category="test", sport="MMA", competition="UFC / MMA", espn="mma/ufc",
         odds="mma_mixed_martial_arts", markets="h2h", enabled=True),
    # ---------------- TEST 2 ----------------
    # ESPN без параметрів віддає лише матчі за участі топ-25 команд — природний ліміт кількості
    dict(key="ncaab", category="test2", sport="Basketball", competition="NCAAB", espn="basketball/mens-college-basketball",
         odds="basketball_ncaab", markets="h2h,totals", level="ncaa", enabled=True),
    dict(key="wncaab", category="test2", sport="Basketball", competition="NCAAW (жінки)", espn="basketball/womens-college-basketball",
         odds="basketball_wncaab", markets="h2h,totals", level="ncaaw", enabled=True),
    # NBL: у ESPN лише результати (без статистики команд) — база з набраних/пропущених очок
    dict(key="nbl", category="test2", sport="Basketball", competition="NBL (Австралія)", espn="basketball/nbl",
         odds="basketball_nbl", markets="h2h,totals", level="nbl", enabled=True),
    # ---------------- TEST 3: кіберспорт (OddsPapi, коефіцієнти Pinnacle; ліміт — lab/esports.py) ----------------
    dict(key="cs2", category="test3", sport="Esports", competition="CS2", oddspapi_sport=17, winner_market=171,
         markets="h2h", enabled=True),
    dict(key="lol", category="test3", sport="Esports", competition="League of Legends", oddspapi_sport=18,
         winner_market=181, markets="h2h", enabled=True),
]

# (ключ, назва, підпис) — порядок = пріоритет при нестачі бюджету/кредитів
CATEGORIES = [("core", "Core", "NBA · топ-ліги · теніс"),
              ("test", "Test", "Бундесліга · NHL · UFC"),
              ("test2", "Test 2", "NCAAB · NCAAW · NBL"),
              ("test3", "Test 3", "Кіберспорт · CS2 · LoL")]
CAT_KEYS = [c[0] for c in CATEGORIES]

ODDS_MONTH_CAP = 480        # з 500 безкоштовних; запас на ручні перевірки
TEST_RESERVE = 60           # якщо до ліміту лишилось менше — test/test2-ліги не запитуються


def enabled(category=None):
    return [l for l in LEAGUES if l["enabled"] and (category is None or l["category"] == category)]
