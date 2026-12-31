"""Виклик Claude через Batch API з JSON-схемою + облік витрат і жорсткі ліміти бюджету."""
import json, os, time, datetime as dt
import anthropic
from .common import ROOT, utcnow, save_json
from . import prompt, config

MODEL = "claude-sonnet-5-5"
EFFORT = "medium"
MAX_TOKENS = 8000
# Batch = 50% від стандартної ціни Sonnet 5.5 ($2 / $10 за 1M токенів)
PRICE_IN, PRICE_OUT = 1.00 / 1e6, 5.00 / 1e6
DAILY_CAP, MONTH_CAP = 0.40, 10.00   # з 31.12.2026: $10 на календарний місяць (було $4.80 на весь час)
EST_COST_PER_MATCH = 0.008  # заміряно 28.12: ~$0.006 за матч (Sonnet 5.5 Batch, effort medium)
LEDGER = os.path.join(ROOT, "data", "spend.json")


def _ledger():
    try:
        return json.load(open(LEDGER, encoding="utf-8"))
    except (OSError, ValueError):
        return {"total": 0.0, "days": {}, "batches": []}


def spent_today():
    return _ledger()["days"].get(utcnow().strftime("%Y-%m-%d"), 0.0)


def spent_month():
    m = utcnow().strftime("%Y-%m")
    return sum(v for d, v in _ledger()["days"].items() if d.startswith(m))


def budget_left():
    return max(0.0, min(DAILY_CAP - spent_today(), MONTH_CAP - spent_month()))


def _record(batch_id, cost, n, tin, tout):
    L = _ledger()
    day = utcnow().strftime("%Y-%m-%d")
    L["total"] = round(L["total"] + cost, 6)
    L["days"][day] = round(L["days"].get(day, 0.0) + cost, 6)
    L["batches"].append(dict(id=batch_id, at=utcnow().isoformat(), requests=n, input_tokens=tin,
                             output_tokens=tout, cost_usd=round(cost, 6)))
    save_json(LEDGER, L)


def request_params(pkg):
    has_totals = (pkg.get("market_lines") or {}).get("totals_line") is not None
    return dict(model=MODEL, max_tokens=MAX_TOKENS, system=prompt.SYSTEM,
                output_config={"effort": EFFORT,
                               "format": {"type": "json_schema", "schema": prompt.schema(pkg["sport"], has_totals)}},
                messages=[{"role": "user", "content": prompt.user_message(pkg)}])


def run_batch(pkgs, poll_every=30, max_wait=3 * 3600):
    """Надсилає пакети одним batch, чекає, повертає {id: model_json | {'_error': ...}} і вартість."""
    if not pkgs:
        return {}, 0.0
    allowed = int(budget_left() / EST_COST_PER_MATCH)
    if allowed <= 0:
        raise RuntimeError(f"бюджет вичерпано (сьогодні ${spent_today():.3f}, ліміт ${DAILY_CAP}/день; "
                           f"за місяць ${spent_month():.2f} з ${MONTH_CAP})")
    if len(pkgs) > allowed:
        print(f"Бюджет дозволяє {allowed} з {len(pkgs)} — спершу core, потім test, test2; у межах категорії найраніші")
        rank = {c: i for i, c in enumerate(config.CAT_KEYS)}
        pkgs = sorted(pkgs, key=lambda p: (rank.get(p.get("category"), 99), p["start"]))[:allowed]
    client = anthropic.Anthropic()
    pkgs = [{k: v for k, v in p.items() if k not in ("category", "league")} | {"_cat": p.get("category")} for p in pkgs]
    reqs = [{"custom_id": p["id"], "params": request_params({k: v for k, v in p.items() if k != "_cat"})} for p in pkgs]
    batch = client.messages.batches.create(requests=reqs)
    print(f"Batch {batch.id}: {len(reqs)} запитів надіслано")
    t0 = time.time()
    while True:
        b = client.messages.batches.retrieve(batch.id)
        if b.processing_status == "ended":
            break
        if time.time() - t0 > max_wait:
            client.messages.batches.cancel(batch.id)
            raise RuntimeError("batch не завершився вчасно — скасовано")
        time.sleep(poll_every)
    out, tin, tout = {}, 0, 0
    for r in client.messages.batches.results(batch.id):
        if r.result.type != "succeeded":
            out[r.custom_id] = {"_error": r.result.type}
            continue
        msg = r.result.message
        tin += msg.usage.input_tokens + (msg.usage.cache_read_input_tokens or 0) + (msg.usage.cache_creation_input_tokens or 0)
        tout += msg.usage.output_tokens
        if msg.stop_reason == "refusal":
            out[r.custom_id] = {"_error": "refusal"}
            continue
        if msg.stop_reason == "max_tokens":
            out[r.custom_id] = {"_error": "max_tokens"}
            continue
        text = next((x.text for x in msg.content if x.type == "text"), "")
        try:
            out[r.custom_id] = json.loads(text)
        except json.JSONDecodeError:
            out[r.custom_id] = {"_error": "invalid_json"}
    cost = tin * PRICE_IN + tout * PRICE_OUT
    _record(batch.id, cost, len(reqs), tin, tout)
    print(f"Готово за {int(time.time() - t0)} с | токени: вхід {tin}, вихід {tout} | вартість ${cost:.4f}")
    return out, cost
