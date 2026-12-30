"""Пропускає лише перший запуск за день після 18:00 за Варшавою. Cron у daily.yml стоять у UTC для зими й літа;
усі зайві спроби (раніше 18:00 або коли сьогодні вже відпрацювали) завершуються тут за кілька секунд."""
import json, os, sys, datetime as dt
from zoneinfo import ZoneInfo
from .common import ROOT

MARK = os.path.join(ROOT, "data", "last_run.json")
TZ = ZoneInfo("Europe/Warsaw")


def today():
    return dt.datetime.now(TZ).strftime("%Y-%m-%d")


def done_today():
    try:
        return json.load(open(MARK, encoding="utf-8")).get("date") == today()
    except (OSError, ValueError):
        return False


def mark_done():
    os.makedirs(os.path.dirname(MARK), exist_ok=True)
    json.dump({"date": today(), "at": dt.datetime.now(TZ).isoformat(timespec="minutes")}, open(MARK, "w", encoding="utf-8"))


if __name__ == "__main__":
    now = dt.datetime.now(TZ)
    ok = now.hour >= 18 and not done_today()
    print(f"Варшава {now:%Y-%m-%d %H:%M} → {'запуск' if ok else 'пропуск'}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        open(out, "a").write(f"run={'true' if ok else 'false'}\n")
    sys.exit(0)
