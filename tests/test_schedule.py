"""Перевірка розкладу, gate і сторожа на зимовому й літньому часі, з запізненнями GitHub: python -m tests.test_schedule"""
import datetime as dt
import sys
from zoneinfo import ZoneInfo

from lab import gate, notify

TZ = ZoneInfo("Europe/Warsaw")
WINTER, SUMMER = dt.date(2026, 12, 30), dt.date(2027, 7, 15)
CASES = 0


def check(cond, msg):
    global CASES
    CASES += 1
    assert cond, msg


def at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=TZ).astimezone(dt.timezone.utc)


def watchdog_at(now_utc, last_date):
    notify.utcnow = lambda: now_utc
    notify._daily_running = lambda: False
    real = notify._json
    notify._json = lambda p, d: {"date": last_date, "at": last_date + "T19:45+01:00"} if p == notify.LAST else real(p, d)
    try:
        return notify.watchdog()
    finally:
        notify._json = real


def main():
    # 1. Спроби запуску: однакові ключові години взимку й улітку, усі після 18:00
    for day in (WINTER, SUMMER):
        a = notify.attempts(day)
        for t in ("18:07", "18:37", "19:17", "19:47"):
            check(t in a, f"{day}: немає спроби {t} → {a}")
        check(all(x >= "18:00" for x in a), f"{day}: спроба до 18:00 → {a}")
    check(notify.attempts(WINTER)[-1] == "19:47", "взимку остання спроба має бути 19:47")

    # 2. Gate: кожен cron у кожен сезон — пропуск до 18:00, запуск після (якщо сьогодні ще не було)
    import re
    yml = open(".github/workflows/daily.yml", encoding="utf-8").read()
    crons = re.findall(r'cron:\s*"(\d+) (\d+) \* \* \*"', yml)
    check(len(crons) >= 4, "замало cron")
    for day in (WINTER, SUMMER):
        for m, h in crons:
            local = dt.datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=dt.timezone.utc).astimezone(TZ)
            check(local.date() == day, f"cron {h}:{m} UTC переходить на інший день за Варшавою")
            check((local.hour >= 18) == (local.strftime("%H:%M") in notify.attempts(day)), "gate і attempts() розходяться")
    check(all(int(m) != 0 for m, h in crons), "cron рівно о :00 — GitHub їх часто пропускає")
    # Зовнішні будильники: workflow_dispatch без force проходить ту саму перевірку gate (без дублів)
    check("workflow_dispatch:" in yml and "force:" in yml, "немає workflow_dispatch з параметром force")
    check('= "workflow_dispatch" ]; then python -m lab.gate' in yml, "виклик через API обходить gate → можливі дублі")
    check("inputs.force" in yml, "force не перевіряється")


    # 3. Сторож — випадок 30.12: запустився о 02:23 замість 21:23, учорашній запуск був → мовчить
    check(watchdog_at(at(WINTER, "02:23"), "2026-12-29") is None, "хибна тривога вночі")
    # звичайний час, запуск був
    check(watchdog_at(at(dt.date(2026, 12, 29), "21:23"), "2026-12-29") is None, "хибна тривога о 21:23")
    # звичайний час, запуску не було → тривога за сьогодні
    r = watchdog_at(at(WINTER, "21:23"), "2026-12-29")
    check(r and "30.12 запуску не було" in r and "до 19:47" in r, f"немає тривоги / неправильний текст: {r}")
    # сторож запізнився на наступний день до 18:00 → тривога саме за пропущений вечір
    r = watchdog_at(at(dt.date(2026, 12, 31), "03:00"), "2026-12-29")
    check(r and "30.12 запуску не було" in r, f"пізній сторож: {r}")
    # сторож запізнився до вечора наступного дня, коли сьогоднішні спроби ще йдуть → не панікувати за сьогодні
    r = watchdog_at(at(dt.date(2026, 12, 31), "18:30"), "2026-12-30")
    check(r is None, f"тривога, поки ще йдуть сьогоднішні спроби: {r}")
    # літо: сторож о 22:23, запуск був сьогодні
    check(watchdog_at(at(SUMMER, "22:23"), SUMMER.isoformat()) is None, "літо: хибна тривога")
    # літо: тексти тривог беруть літній розклад
    r = watchdog_at(at(SUMMER, "22:23"), "2027-07-14")
    check(r and "15.07 запуску не було" in r, f"літо: {r}")

    # 4. Gate: сьогоднішня дата — за Варшавою
    check(len(gate.today()) == 10, "gate.today() має бути YYYY-MM-DD")
    print(f"OK: {CASES} перевірок розкладу, gate і сторожа")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
