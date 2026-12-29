"""Щоденний запуск: закрити минулі → зібрати нові → ШІ (Batch) → рішення кодом → журнал → статистика.

python -m lab.run_daily [--hours 25] [--dry]     (--dry: без виклику ШІ і без запису в журнал)
"""
import argparse, json, os, sys
from .common import ROOT, utcnow, parse_utc
from . import collect, journal, llm, decide, prompt


def main(hours, dry):
    n = journal.settle()
    print(f"Закрито прогнозів: {n}")
    out = collect.run(hours, set(), not dry)  # dry — без витрати кредитів Odds API
    data = json.load(open(os.path.join(out, "packages.json"), encoding="utf-8"))
    market = json.load(open(os.path.join(out, "market.json"), encoding="utf-8"))
    have = journal.ids()
    pkgs = [p for p in data["packages"] if p["id"] not in have]
    pre = [s for s in data["skipped"] if s["id"] not in have]
    if dry:
        print(f"[dry] до ШІ пішло б: {len(pkgs)}, відсіяно кодом: {len(pre)}")
        return
    try:
        results, cost = llm.run_batch(pkgs) if pkgs else ({}, 0.0)
    except RuntimeError as e:  # бюджет вичерпано / batch не завершився — журналимо решту, не падаємо
        print("ШІ пропущено:", e)
        results, cost = {}, 0.0
    rows, now = [], utcnow()
    by_id = {p["id"]: p for p in pkgs}
    for pid, m in results.items():
        p = by_id[pid]
        if "_error" in m:
            print(f"  помилка ШІ {pid}: {m['_error']}")
            continue
        dec = decide.decide(p, m, market.get(pid))
        row = journal.row_from(p, m, dec, llm.MODEL, prompt.PROMPT_VERSION, market.get(pid))
        if parse_utc(p["start"]) <= now:  # відповідь прийшла після старту — прогноз не зараховується
            row.update(decision="SKIP", skip_code="LATE", skip_reason="відповідь ШІ надійшла після початку події",
                       stake_pct=0, probs_json="", baseline_json="", market_novig_json="")
        rows.append(row)
    for s in pre:
        if s["code"] != "NO_ODDS":  # без коефіцієнтів — не пишемо, завтра можуть з'явитись
            rows.append(journal.row_prefilter(s, s))
    added = journal.append(rows)
    st = journal.stats()
    from . import gate
    gate.mark_done()
    print(f"Додано в журнал: {added} | витрати ШІ цього запуску: ${cost:.4f}")
    for cat, c in st["categories"].items():
        print(f"  [{cat}] рахунки: " + " | ".join(
            f'{a["strategy"]} ${a["balance"]:.2f}{" (згорів)" if a["burned"] else ""}' for a in c["accounts"]))
        b = c["bets"]
        print(f"  [{cat}] записів {c['total']} (відкрито {c['open']}, ставок у грі {c['open_bets']}) | "
              f"закрито ставок {b['n']}: ROI {b['roi_pct']}% | Brier ШІ/база/ринок (h2h): "
              f"{c['brier_same']['model']['h2h'][0]}/{c['brier_same']['baseline']['h2h'][0]}/{c['brier_same']['market']['h2h'][0]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=25)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, ".env"))
    except ImportError:
        pass
    main(a.hours, a.dry)
