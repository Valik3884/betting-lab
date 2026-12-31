"""Збирає статичну сторінку для GitHub Pages у папку site/: index.html + дані (без жодних ключів)."""
import json, os, shutil
from .common import ROOT
from . import journal, odds, llm, bank

SITE = os.path.join(ROOT, "site")
PUBLIC = ["id", "category", "league", "competition", "sport", "start", "match", "decision", "skip_code", "skip_reason",
          "market", "pick", "totals_line", "p_pct", "baseline_p_pct", "fair_odds", "market_odds", "best_odds",
          "implied_pct", "edge_pct", "confidence", "data_quality", "stake_pct", "probs_json", "baseline_json",
          "market_novig_json", "summary", "risk", "adjustment", "prompt_version", "status", "score", "winner",
          "result", "pnl", "settled_at"]


def build():
    shutil.rmtree(SITE, ignore_errors=True)
    os.makedirs(SITE)
    shutil.copy(os.path.join(ROOT, "web", "index.html"), SITE)
    st = journal.stats()
    J = journal.load()
    _, stakes = bank.accounts(J)
    rows = [{**{k: r.get(k, "") for k in PUBLIC}, "stakes": stakes.get(r["id"], {})} for r in J]
    L = llm._ledger()
    try:
        last = json.load(open(os.path.join(ROOT, "data", "last_run.json"), encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    st["budget"] = dict(ai_spent_total=round(L["total"], 4), ai_spent_month=round(llm.spent_month(), 4),
                        ai_cap_month=llm.MONTH_CAP,
                        odds_credits_month=odds.credits_used_this_month(), odds_cap_month=odds.MONTH_CAP,
                        last_run=last.get("at"))
    json.dump(st, open(os.path.join(SITE, "stats.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(rows, open(os.path.join(SITE, "journal.json"), "w", encoding="utf-8"), ensure_ascii=False)
    open(os.path.join(SITE, ".nojekyll"), "w").close()
    print(f"site/: {len(rows)} записів")


if __name__ == "__main__":
    build()
