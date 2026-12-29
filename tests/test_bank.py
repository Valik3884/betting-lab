"""Перевірка lab/bank.py на штучних сценаріях з відомою відповіддю: python -m tests.test_bank"""
import sys
from lab import bank

S = {s["key"]: s for s in bank.STRATEGIES}


def row(i, created, odds, p, result="", settled="", cat="core", start=None):
    return dict(id=f"m{i}", created_at=created, category=cat, decision="BET", p_pct=str(p), market_odds=str(odds),
                status="settled" if settled else "open", result=result, settled_at=settled, start=start or created)


def approx(a, b, eps=0.011):
    assert abs(a - b) <= eps, (a, b)


def main():
    # 1) одна ставка GSW@PHX: p=56%, 1.91 → ¼К = 1.912%, ½К = 3.824%
    approx(bank.stake_pct(S["balanced"], 56, 1.91), 1.9121, 0.001)
    approx(bank.stake_pct(S["aggressive"], 56, 1.91), 3.8242, 0.001)
    assert bank.stake_pct(S["balanced"], 50, 1.95) == 0.5        # мінімум
    assert bank.stake_pct(S["aggressive"], 70, 3.0) == 6.0        # максимум

    # 2) два запуски: день 1 — 4 ставки, 2 виграли (@2.0), 2 програли; день 2 — ставка від НОВОГО балансу
    d1, s1, d2 = "2026-12-28T17:00:00+00:00", "2026-12-29T16:00:00+00:00", "2026-12-29T17:00:00+00:00"
    R = [row(1, d1, 2.0, 60, "W", s1), row(2, d1, 2.0, 60, "W", s1), row(3, d1, 2.0, 60, "L", s1),
         row(4, d1, 2.0, 60, "L", s1), row(5, d2, 2.0, 60)]
    a, per = bank.simulate(R, S["extreme"])
    assert all(per[f"m{i}"]["stake"] == 10.0 for i in range(1, 5))   # усі від $100 на старті, порядок не важливий
    approx(a["balance"], 100.0)                                       # +10 +10 −10 −10
    assert per["m5"]["stake"] == 10.0 and a["open_bets"] == 1
    a, per = bank.simulate(R, S["conservative"])
    assert per["m1"]["stake"] == 1.0

    # 3) 12 ставок за вечір у Екстремальній: 12×10% = 120% > 100% → пропорційно до $100/12 = $8.33
    R = [row(i, d1, 2.0, 60) for i in range(12)]
    a, per = bank.simulate(R, S["extreme"])
    assert all(v["stake"] == 8.33 and v["scaled"] for v in per.values()), per
    assert sum(v["stake"] for v in per.values()) <= 100

    # 4) гроші в незакритих ставках: день 1 — 6 ставок по $10 (не закриті), день 2 — 6 нових: вільно лише $40
    R = [row(i, d1, 2.0, 60) for i in range(6)] + [row(10 + i, d2, 2.0, 60) for i in range(6)]
    a, per = bank.simulate(R, S["extreme"])
    assert all(per[f"m{10+i}"]["stake"] == 6.66 for i in range(6)), [per[f"m{10+i}"] for i in range(6)]

    # 5) «згорів»: Екстремальна програє 23 запуски поспіль (×0.9) → 100×0.9^22 = 9.85 < 10 → заморожено
    R, bal = [], 100.0
    for k in range(25):
        c = f"2027-01-{k+1:02d}T17:00:00+00:00"
        st = f"2027-01-{k+1:02d}T23:00:00+00:00"
        R.append(row(k, c, 2.0, 60, "L", st))
    a, per = bank.simulate(R, S["extreme"])
    assert a["burned"], a
    frozen = [per[f"m{k}"]["stake"] for k in range(25)]
    assert frozen[21] > 0 and frozen[22] == 0 and frozen[24] == 0, frozen
    assert a["balance"] >= 9 and a["balance"] < 10, a["balance"]
    assert a["worst_streak"] == 22 and a["max_dd"] < -0.9
    # Надійна на тих самих поразках не «горить» (немає правила)
    a2, _ = bank.simulate(R, S["conservative"])
    assert not a2["burned"]

    # 6) повернення (P) і скасування (V) не змінюють баланс
    R = [row(1, d1, 2.0, 60, "P", s1), row(2, d1, 2.0, 60, "V", s1)]
    a, _ = bank.simulate(R, S["extreme"])
    approx(a["balance"], 100.0)
    print("bank: усі 6 сценаріїв пройдено")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
