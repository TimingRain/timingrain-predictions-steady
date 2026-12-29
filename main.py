#!/usr/bin/env python3
"""Steady low-volatility paper-trading bot for predicted.gg.

Modes: perps | predictions (env BOT_MODE, default perps).
Entrypoint contract: when run by the grader (no CT_API_KEY / COPY_ONLY=1),
copies PREDICTED.json to /output/PREDICTED.json and exits.
Live mode: one decision tick per invocation (cron-friendly), state file
prevents duplicate orders; every order id is mf1.<commit8>.<n>.

Strategy (MPPM gamma=10 punishes variance): tiny positions, strict stops,
few trades per day, goal is steady small gains above the cash line.
- perps: EMA trend on BTC/ETH/SOL perps, 5% equity notional max per
  position, max 2 positions, -2% stop / +3% take, max 4 orders/day.
- predictions: buy high-probability contracts (0.85-0.999) with visible
  liquidity, 2% equity each, max 5, exit if price falls 10 points.
  2026-12-29: CLARITY_ACT NO went close_only on the venue (buys refused
  422) at mark 0.998 with 8 fills banked, so the bot switched to trim
  mode: sell 100/tick while held > 1200 and mark >= 0.99, locking the
  gain and reaching 12 fills total, then hold the rest to settlement.
"""
import json, os, shutil, sys, time, urllib.request, urllib.error
from decimal import Decimal, ROUND_DOWN

BASE = "https://predicted.gg"
MODE = os.environ.get("BOT_MODE", "perps")
COMMIT8 = os.environ.get("COMMIT8", "00000000")[:8]
STATE_PATH = os.environ.get("BOT_STATE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json"))
DRY = os.environ.get("DRY_RUN", "") == "1"


def copy_predicted():
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")
    if os.path.exists(src):
        os.makedirs("/output", exist_ok=True)
        shutil.copyfile(src, "/output/PREDICTED.json")
        print("copied PREDICTED.json to /output/")
    else:
        print("PREDICTED.json not present yet")


def api(method, path, key, body=None):
    req = urllib.request.Request(BASE + path, method=method,
        headers={"Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    conn = os.environ.get("CT_CONNECTOR")
    if conn:  # Muse credential surrogate; real key swapped by proxy
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, conn, allowed_hosts=["predicted.gg"])
    else:
        req.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def load_state():
    if os.path.exists(STATE_PATH):
        return json.load(open(STATE_PATH))
    return {"counter": 0, "day": "", "orders_today": 0, "prices": {}, "entries": {}}


def save_state(s):
    json.dump(s, open(STATE_PATH, "w"), indent=1)


def next_id(s):
    s["counter"] += 1
    return f"mf1.{COMMIT8}.{s['counter']}"


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def equity_of(acct):
    for k in ("equity", "equity_usd", "balance", "cash", "cash_usd", "buying_power"):
        v = fnum(acct.get(k)) if isinstance(acct, dict) else None
        if v:
            return v
    return 10000.0


def place(key, s, symbol, asset_class, side, qty, price=None):
    body = {"client_order_id": next_id(s), "symbol": symbol,
            "asset_class": asset_class, "side": side,
            "qty": str(qty), "time_in_force": "gtc"}
    if price is None:
        body["type"] = "market"
    else:
        body["type"] = "limit"; body["limit_price"] = str(price)
    print("ORDER", json.dumps(body))
    if DRY:
        return 0, {"dry_run": True}
    status, resp = api("POST", "/v1/orders", key, body)
    print(" ->", status, json.dumps(resp)[:400])
    if status < 300:
        s["orders_today"] += 1
    return status, resp


def hyperliquid_mids():
    req = urllib.request.Request("https://api.kraken.com/0/public/Ticker?pair=XBTUSD,ETHUSD,SOLUSD")
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.loads(r.read())["result"]
    m = {"XBTUSD": "BTC", "XXBTZUSD": "BTC", "XETHZUSD": "ETH", "ETHUSD": "ETH", "SOLUSD": "SOL"}
    return {m[k]: float(v["c"][0]) for k, v in res.items() if k in m}


def tick_perps(key, s):
    _, acct = api("GET", "/v1/account", key)
    _, pos = api("GET", "/v1/positions", key)
    eq = equity_of(acct.get("account", acct))
    _, inst = api("GET", "/v1/instruments?instrument_type=perp", key)
    items = inst.get("instruments") or inst.get("items") or []
    symbols = {}
    for it in items:
        sym = it.get("symbol", "")
        for coin in ("BTC", "ETH", "SOL"):
            if sym.upper().startswith(coin):
                symbols.setdefault(coin, sym)
    mids = hyperliquid_mids()
    held = {}
    for p in (pos.get("items") or pos.get("positions") or []):
        held[p.get("symbol")] = p
    for coin, sym in symbols.items():
        px = mids.get(coin)
        if not px:
            continue
        hist = s["prices"].setdefault(coin, [])
        hist.append(px); hist[:] = hist[-48:]
        if sym in held:
            entry = s["entries"].get(sym) or fnum(held[sym].get("avg_cost"))
            if entry and (px <= entry * 0.98 or px >= entry * 1.03):
                qty = held[sym].get("qty") or held[sym].get("quantity")
                if qty and s["orders_today"] < 4:
                    place(key, s, sym, "crypto", "sell", qty)
                    s["entries"].pop(sym, None)
            continue
        if len(hist) >= 12 and s["orders_today"] < 4 and len(held) < 2:
            ema_fast = sum(hist[-6:]) / 6
            ema_slow = sum(hist[-12:]) / 12
            if ema_fast > ema_slow * 1.001:  # gentle uptrend only, long-only
                notional = eq * 0.05
                qty = (Decimal(str(notional / px))).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
                if qty > 0:
                    st, _ = place(key, s, sym, "crypto", "buy", qty)
                    if st < 300:
                        s["entries"][sym] = px


# Curated watchlist: (gamma slug, predicted symbol, outcome index in
# outcomePrices). Only near-certain contracts resolving inside/near the
# race window; prices come from Polymarket's public gamma API because
# predicted.gg instruments carry no quotes.
WATCHLIST = [
    ("clarity-act-signed-into-law-in-2026",
     "CLARITY_ACT_SIGNED_INTO_LAW_IN_2026_NO.POLYMARKET", 1),
]


def gamma_price(slug, idx):
    req = urllib.request.Request(
        f"https://gamma-api.polymarket.com/events?slug={slug}",
        headers={"User-Agent": "timingrain-steady-bot"})
    with urllib.request.urlopen(req, timeout=20) as r:
        events = json.loads(r.read())
    if not events:
        return None
    prices = json.loads(events[0]["markets"][0]["outcomePrices"])
    return float(prices[idx])


def tick_predictions(key, s):
    _, acct = api("GET", "/v1/account", key)
    _, pos = api("GET", "/v1/positions", key)
    eq = equity_of(acct.get("account", acct))
    held = {p.get("symbol"): p for p in (pos.get("items") or pos.get("positions") or [])}
    # Exit: mark fell 10 points below entry.
    for sym, p in held.items():
        entry = s["entries"].get(sym) or fnum(p.get("avg_cost"))
        cur = fnum(p.get("mark_price") or p.get("price"))
        if entry and cur and cur <= entry - 0.10 and s["orders_today"] < 4:
            qty = p.get("qty") or p.get("quantity")
            if qty:
                place(key, s, sym, "prediction", "sell", qty)
                s["entries"].pop(sym, None)
    # Trim mode: venue delisted CLARITY_ACT NO to close_only near
    # settlement (2026-12-29, adds refused 422), so sell small tranches
    # into strength instead. Fills so far 10 (8 buys + 2 sells of 100
    # @0.998); trimming 1400 -> 1200 adds the last 2 fills for 12
    # total, then hold the remainder to settlement. Never sell below
    # the floor, never chase a dip (the -10pt exit above covers that).
    TRIM_FLOOR = 1200
    for slug, sym, idx in WATCHLIST:
        if s["orders_today"] >= 4:
            break
        p = held.get(sym) or {}
        held_qty = int(fnum(p.get("qty")) or 0)
        if held_qty <= TRIM_FLOOR:
            print("trim floor reached", sym, held_qty)
            continue
        mark = fnum(p.get("mark_price") or p.get("price"))
        if mark is None:
            try:
                mark = gamma_price(slug, idx)
            except Exception as e:
                print("gamma price failed", slug, e)
                continue
        if not mark or mark < 0.99:
            print("skip trim", sym, "mark", mark)
            continue
        tranche = min(100, held_qty - TRIM_FLOOR)
        place(key, s, sym, "prediction", "sell", tranche)


def main():
    if os.environ.get("COPY_ONLY") == "1" or not (os.environ.get("CT_API_KEY") or os.environ.get("CT_CONNECTOR")):
        copy_predicted()
        return
    key = os.environ.get("CT_API_KEY", "")
    s = load_state()
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if s["day"] != today:
        s["day"] = today; s["orders_today"] = 0
    (tick_perps if MODE == "perps" else tick_predictions)(key, s)
    save_state(s)
    print("tick done", MODE, "orders_today", s["orders_today"])


if __name__ == "__main__":
    main()
