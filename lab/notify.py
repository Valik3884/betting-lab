"""Щоденне зведення в Telegram після запуску (звичайний Python, без ШІ).

  python -m lab.notify                  зведення останнього запуску → Telegram; оновлює знімок data/telegram.json
  python -m lab.notify --test-telegram  тестове повідомлення (з поточних даних), знімок НЕ змінюється
  python -m lab.notify --print          лише показати текст у консолі, нічого не надсилати

Токен і chat_id — ЛИШЕ зі змінних оточення TELEGRAM_BOT_TOKEN і TELEGRAM_CHAT_ID (у GitHub — Secrets).
Немає змінних або Telegram недоступний → пише в лог і завершується успішно: основний запуск не ламається ніколи.
«Сьогодні» = ставки, створені й закриті після попереднього зведення; зміна балансу — теж відносно нього.
"""
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from .common import ROOT, parse_utc, utcnow
from . import bank, journal, llm

PAGE = "https://valik3884.github.io/betting-lab/"
SNAP = os.path.join(ROOT, "data", "telegram.json")
LAST = os.path.join(ROOT, "data", "last_run.json")
CATS = {"core": "Core · NBA, топ-ліги, теніс", "test": "Test · Бундесліга, NHL, UFC"}
RES = {"W": "✅ виграш", "L": "❌ програш", "P": "↩️ повернення", "V": "скасовано"}
TZ = ZoneInfo("Europe/Warsaw")
MAX_ITEMS = 5


def e(s):
    return html.escape(str(s if s is not None else ""), quote=False)


def money(x, sign=False):
    s = f"${abs(x):,.2f}".replace(",", " ")
    if sign:
        return ("+" if x > 0 else "−" if x < 0 else "±") + s
    return ("−" if x < 0 else "") + s


def change(now, before):
    d = round(now - before, 2)
    if d == 0:
        return "⚪", "без змін"
    p = f" / {'+' if d > 0 else '−'}{abs(d / before * 100):.1f}%" if before else ""
    return ("🟢" if d > 0 else "🔴"), money(d, True) + p


def short(s, n=150):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _json(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return default


def summary(snap=None, test=False, rows=None, last=None):
    """→ (текст повідомлення, новий знімок)."""
    rows = journal.load() if rows is None else rows
    last = _json(LAST, {}) if last is None else last
    snap = snap or {}
    acc, stakes = bank.accounts(rows)
    day = last.get("date") or utcnow().astimezone(TZ).date().isoformat()
    since = parse_utc(snap["at"]) if snap.get("at") else None

    def fresh(iso):  # подія після попереднього зведення (або, якщо його ще не було, — у день запуску)
        if not iso:
            return False
        t = parse_utc(iso)
        return t > since if since else t.astimezone(TZ).date().isoformat() == day

    L_ = llm._ledger()
    L = [f"<b>🎯 Betting Lab</b> · {'.'.join(reversed(day.split('-')))}" + (" · <i>тест</i>" if test else ""),
         f"ШІ: {money(L_.get('total', 0))} / {money(llm.TOTAL_CAP)}"]
    prev, new_bal = snap.get("balances", {}), {}
    labels = {s["key"]: s["label"] for s in bank.STRATEGIES}
    for cat, title in CATS.items():
        L += ["", f"<b>{title}</b>"]
        for a in acc[cat]["accounts"]:
            key = f"{a['strategy']}|{cat}"
            new_bal[key] = a["balance"]
            ic, ch = change(a["balance"], prev.get(key, bank.START))
            if a["burned"]:
                ic, ch = "🔥", ch + " · згорів"
            L.append(f"{ic} {e(labels[a['strategy']])}: <b>{money(a['balance'])}</b> ({ch})")

    new = [r for r in rows if fresh(r["created_at"])]
    bets = [r for r in new if r["decision"] == "BET"]
    analysed = [r for r in new if r.get("prompt_version") not in ("", "prefilter")]
    closed = [r for r in rows if r["decision"] == "BET" and r["status"] == "settled" and fresh(r["settled_at"])]

    L += ["", "<b>Події за день</b>"]
    if closed:
        w = sum(r["result"] == "W" for r in closed)
        l_ = sum(r["result"] == "L" for r in closed)
        L.append(f"• Закрито ставок: {len(closed)} ({w} В · {l_} П)")
        for r in closed[:MAX_ITEMS]:
            st = stakes.get(r["id"], {})
            L.append(f"   {RES.get(r['result'], e(r['result']))} · {e(r['match'])} · {e(r['pick'])} @{e(r['market_odds'])}"
                     + (f" ({e(r['score'])})" if r.get("score") else ""))
            if r["result"] in ("W", "L"):
                L.append("   " + " · ".join(f"{labels[k][0]} " + (money(st[k]["pnl"], True) if st.get(k, {}).get("stake") else "—")
                                        for k in labels))
        if len(closed) > MAX_ITEMS:
            L.append(f"   … і ще {len(closed) - MAX_ITEMS}")
    if bets:
        L.append(f"• Нових ставок: {len(bets)} (ШІ переглянув матчів: {len(analysed)})")
        for r in sorted(bets, key=lambda r: r["start"])[:MAX_ITEMS]:
            L.append(f"   {e(r['competition'])}: {e(r['match'])} — <b>{e(r['pick'])}</b> @{e(r['market_odds'])}"
                     f" · перевага +{e(r['edge_pct'])}% · впевненість {e(r['confidence'])}/10")
            if r.get("risk"):
                L.append(f"   <i>Адвокат диявола: {e(short(r['risk']))}</i>")
        if len(bets) > MAX_ITEMS:
            L.append(f"   … і ще {len(bets) - MAX_ITEMS}")
    elif analysed:
        L.append(f"• ШІ переглянув матчів: {len(analysed)} — жодної ставки, що пройшла б фільтри. Чекаємо.")
    if not closed and not bets and not analysed:
        L.append("Сьогодні нових сигналів немає — чекаємо.")
    if closed:
        L.append("   <i>Н — Надійна, З — Збалансована, Р — Ризикова, Е — Екстремальна</i>")
    L += ["", f'<a href="{PAGE}">Відкрити дашборд →</a>']
    text = "\n".join(L)
    if len(text) > 4000:  # ліміт Telegram — 4096 символів
        text = text[:3900].rsplit("\n", 1)[0] + f'\n…\n\n<a href="{PAGE}">Повністю — на дашборді →</a>'
    return text, dict(balances=new_bal, at=utcnow().isoformat())


def send(text):
    """True — надіслано. Будь-яка проблема → повідомлення в лог і False (без винятків)."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("Telegram: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не задано — відправку пропущено")
        return False
    body = json.dumps(dict(chat_id=chat, text=text, parse_mode="HTML", disable_web_page_preview=True)).encode()
    for attempt in range(3):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                if json.loads(r.read().decode()).get("ok"):
                    print("Telegram: зведення надіслано")
                    return True
        except urllib.error.HTTPError as err:
            try:
                why = json.loads(err.read().decode()).get("description", "")
            except Exception:  # noqa: BLE001
                why = ""
            print(f"Telegram: помилка {err.code} {why}".replace(token, "***"))
            if err.code in (400, 401, 403, 404):  # неправильний токен/chat_id — повтор не допоможе
                return False
        except Exception as err:  # noqa: BLE001 — мережа/таймаут: не ламаємо запуск
            print(f"Telegram: недоступний ({type(err).__name__})")
        time.sleep(3 * (attempt + 1))
    return False


def main(argv):
    test, only_print = "--test-telegram" in argv, "--print" in argv
    try:
        text, new = summary(_json(SNAP, {}), test)
    except Exception as err:  # noqa: BLE001 — збій зведення не має ламати запуск
        print(f"Telegram: не вдалося скласти зведення ({type(err).__name__}: {err})")
        return
    if only_print:
        print(text)
        return
    send(text)
    if not test:  # знімок оновлюємо завжди (і без токена), щоб «сьогодні» не накопичувалось
        json.dump(new, open(SNAP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
