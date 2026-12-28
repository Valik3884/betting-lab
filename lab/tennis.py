"""Теніс: Elo з Tennis Abstract (топ-100, щотижня) + форма й втома з ESPN."""
import re, datetime as dt
from .common import http_json, norm, parse_utc

SURFACE = [  # ключове слово в назві турніру -> покриття
    (r"australian open|brisbane|adelaide|auckland|hong kong|united cup|hobart|canberra|perth|sydney|dubai|doha|abu dhabi|"
     r"indian wells|miami|us open|cincinnati|canada|toronto|montreal|shanghai|beijing|tokyo|vienna|basel|paris masters|"
     r"rolex paris|atp finals|wta finals|rotterdam|marseille|montpellier|dallas|delray|acapulco|los cabos|washington|"
     r"winston|astana|chengdu|zhuhai|almaty|stockholm|antwerp|metz|belgrade|next gen|wuhan|seoul|osaka|ningbo|guadalajara|"
     r"san diego|austin|merida|monterrey|cleveland|linz|abu|singapore|jiddah|jeddah|riyadh", "Hard"),
    (r"roland garros|french open|monte carlo|madrid|rome|internazionali|barcelona|munich|hamburg|bastad|gstaad|kitzbuhel|"
     r"umag|buenos aires|rio|santiago|estoril|geneva|lyon|marrakech|bucharest|houston|charleston|bogota|rabat|palermo|"
     r"prague|strasbourg|stuttgart open clay|parma|iasi|cluj", "Clay"),
    (r"wimbledon|queen|halle|eastbourne|s.hertogenbosch|stuttgart|mallorca|nottingham|berlin|bad homburg|newport|birmingham", "Grass"),
]
ELO_COLS = {"elo": 3, "hard": 5, "clay": 7, "grass": 9}


def surface_of(tournament):
    t = (tournament or "").lower()
    for pat, s in SURFACE:
        if re.search(r"\b(?:" + pat + r")\b", t):
            return s
    return None


def elo_table(tour):
    html = http_json(f"https://tennisabstract.com/reports/{tour}_elo_ratings.html", ttl=24 * 3600, raw=True)
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 10 or not cells[0].isdigit():
            continue
        try:
            out[norm(cells[1])] = dict(name=cells[1], rank=int(cells[0]), age=cells[2],
                                       **{k: float(cells[i]) for k, i in ELO_COLS.items() if cells[i]})
        except ValueError:
            continue
    return out


def player_form(name, done, before):
    n = norm(name)
    ms = [m for m in done if parse_utc(m["start"]) < before and n in (norm(m["a"]), norm(m["b"]))]
    ms.sort(key=lambda m: m["start"])
    last14 = [m for m in ms if parse_utc(m["start"]) >= before - dt.timedelta(days=14)]
    lines = [f'{m["start"][:10]} {m["tournament"][:28]} vs {m["b"] if norm(m["a"]) == n else m["a"]}: '
             f'{"W" if norm(m.get("winner", "")) == n else "L"} {m.get("score", "")}' for m in ms[-8:]]
    return dict(matches_found=len(ms), wins=sum(norm(m.get("winner", "")) == n for m in ms),
                matches_last14=len(last14), recent=lines)


def tennis_package(m, tour, elo, done):
    start = parse_utc(m["start"])
    surf = surface_of(m["tournament"])
    gaps = ["статистика подачі (% 1-ї подачі, Hold/Break) недоступна безкоштовно"]
    if not surf:
        gaps.append(f"покриття турніру невідоме: {m['tournament']}")
    pkg = {}
    for side, nm in (("player_a", m["a"]), ("player_b", m["b"])):
        e = elo.get(norm(nm))
        if not e:
            gaps.append(f"{nm}: немає в топ-100 Elo")
        f = player_form(nm, done, start)
        if f["matches_found"] < 5:
            gaps.append(f"{nm}: лише {f['matches_found']} матчів у даних за останні тижні")
        pkg[side] = dict(player=nm, elo=e, surface_elo=(e or {}).get((surf or "").lower()), form=f)
    pkg.update(tournament=m["tournament"], round=m.get("round"), surface=surf, tour=tour.upper())
    return pkg, gaps
