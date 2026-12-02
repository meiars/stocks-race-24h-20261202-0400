"""Fast approximate backtester for stocks-race bot variants.

Fill model (approx of the kit harness): orders decided on bar t fill at bar
t+1 open. Buy: fee 10bps on notional, slippage +5bps, impact M=1+a*(1/D1+1/D2)
on the fill bar's o_depth (a = notional after fee, micro-USDC). Sell: gross
at open, slippage -5bps, impact /M, fee 10bps on gross. Final liquidation at
last close vs c_depth. Prices are raw ints (price_scale 7, qty_scale 8);
value_micro(qty, price) = qty*price/1e9.
"""
import gzip, json, math, itertools, sys

KIT = "/home/hatch/workspace/makefun/stocks-race-24h-20261202-0400/stocks-race-24h-20261202-0400-kit"
SYMS = ["NVDAX", "QQQX", "SPYX", "TSLAX"]

def load():
    data = {}
    for sym in SYMS:
        bars = []
        with gzip.open(f"{KIT}/dataset/bars/{sym}.ndjson.gz", "rt") as f:
            for line in f:
                b = json.loads(line)
                bars.append({
                    "t": b["t"], "o": int(b["o"]), "h": int(b["h"]),
                    "l": int(b["l"]), "c": int(b["c"]),
                    "od": [int(x) for x in b["o_depth"]],
                    "cd": [int(x) for x in b["c_depth"]],
                })
        data[sym] = bars
    return data

DATA = load()
N = 1440

def ema_series(closes, span):
    out = [None] * len(closes)
    if len(closes) < span:
        return out
    v = sum(closes[:span]) / span
    out[span - 1] = v
    k = 2 / (span + 1)
    for i in range(span, len(closes)):
        v += k * (closes[i] - v)
        out[i] = v
    return out

def backtest(p):
    """p: dict fast, slow, confirm_bps, stop_bps, take_bps, trail_bps,
    size_frac (of equity per asset), symbols (list), hour_start/hour_end (UTC
    entry window, None = always), min_hold_bars."""
    closes = {s: [b["c"] for b in DATA[s]] for s in SYMS}
    emas = {s: (ema_series(closes[s], p["fast"]), ema_series(closes[s], p["slow"])) for s in SYMS}
    cash = 1000_000_000  # micro-USDC
    pos = {}  # sym -> [qty_raw, cost_micro, peak_close, entry_bar]
    trades = 0
    equity_peak = cash
    max_dd = 0.0
    pending = []  # (fill_bar_index, order) filled at next bar open
    # we process bar by bar: at bar i we decide on closes up to i; orders fill at i+1 open
    for i in range(N):
        # apply fills decided at i-1, at bar i open
        new_pending = []
        for (sym, side, amount) in pending:
            b = DATA[sym][i]
            if side == "buy":
                fee = amount * 0.001
                a = amount - fee
                D = b["od"]
                M = 1 + a * (1 / D[0] + 1 / D[1]) if len(D) >= 2 else 1.0
                fill_price = b["o"] * 1.0005 * M
                qty = a * 1e9 / fill_price
                pos[sym] = [qty, amount, b["o"], i]
            else:
                qty = amount  # qty raw
                if sym not in pos:
                    continue
                D = b["od"]
                gross = qty * b["o"] / 1e9
                M = 1 + gross * (1 / D[0] + 1 / D[1]) if len(D) >= 2 else 1.0
                proceeds = gross * 0.9995 / M
                proceeds -= gross * 0.001
                cash += proceeds
                del pos[sym]
                trades += 1
        pending = new_pending
        # equity mark
        eq = cash + sum(q * DATA[s][i]["c"] / 1e9 for s, (q, _, _, _) in pos.items())
        if eq > equity_peak:
            equity_peak = eq
        dd = (equity_peak - eq) / equity_peak
        if dd > max_dd:
            max_dd = dd
        if i == N - 1:
            break
        # decide on bar i closes
        hour = (DATA["NVDAX"][i]["t"] // 3600000) % 24
        in_window = True
        if p.get("hour_start") is not None:
            in_window = p["hour_start"] <= hour < p["hour_end"]
        orders = []
        for sym in p["symbols"]:
            fast, slow = emas[sym]
            if i < 1 or fast[i] is None or slow[i] is None:
                continue
            gap_now = fast[i] - slow[i]
            gap_prev = (fast[i - 1] - slow[i - 1]) if fast[i - 1] is not None and slow[i - 1] is not None else None
            c = closes[sym][i]
            if sym in pos:
                q, cost, peak, ebar = pos[sym]
                if c > peak:
                    pos[sym][2] = c
                    peak = c
                value = q * c / 1e9
                up = value >= cost * (1 + p["take_bps"] / 10000)
                down = value <= cost * (1 - p["stop_bps"] / 10000)
                trail = c <= peak * (1 - p["trail_bps"] / 10000)
                cross_back = gap_prev is not None and gap_prev > 0 and gap_now <= 0
                min_hold = i - ebar >= p.get("min_hold", 0)
                if min_hold and (up or down or trail or cross_back):
                    orders.append((sym, "sell", q))
                continue
            if not in_window:
                continue
            if gap_prev is None:
                continue
            crossed = gap_prev <= 0 and gap_now > 0
            confirmed = c >= slow[i] * (1 + p["confirm_bps"] / 10000)
            if crossed and confirmed and len(pos) + len([o for o in orders if o[1] == "buy"]) < p["slots"]:
                slice_amt = min(eq * p["size_frac"], eq * 0.5, cash)
                if slice_amt >= 1_000_000:
                    orders.append((sym, "buy", slice_amt))
                    cash -= slice_amt
        # sells free cash only at next fill; buys limited by current cash
        pending = orders
    # final liquidation at last close
    for sym, (q, cost, peak, ebar) in list(pos.items()):
        b = DATA[sym][N - 1]
        D = b["cd"]
        gross = q * b["c"] / 1e9
        M = 1 + gross * (1 / D[0] + 1 / D[1]) if len(D) >= 2 else 1.0
        proceeds = gross * 0.9995 / M
        proceeds -= gross * 0.001
        cash += proceeds
        trades += 1
    pnl = (cash - 1000_000_000) / 1e6
    return pnl, trades, max_dd

if __name__ == "__main__":
    base = dict(fast=30, slow=90, confirm_bps=10, stop_bps=250, take_bps=500,
                trail_bps=200, size_frac=0.25, symbols=SYMS, slots=4,
                hour_start=None, hour_end=None, min_hold=0)
    print("v2 approx:", [round(x, 2) for x in backtest(base)])
    grid = []
    for fast, slow in [(12, 48), (30, 90), (60, 180), (20, 60), (45, 120)]:
        for stop, take, trail in [(250, 500, 200), (150, 300, 120), (400, 800, 300), (200, 1000, 250)]:
            p = dict(base, fast=fast, slow=slow, stop_bps=stop, take_bps=take, trail_bps=trail)
            pnl, tr, dd = backtest(p)
            grid.append((pnl, tr, dd, fast, slow, stop, take, trail))
    grid.sort(reverse=True)
    for row in grid[:12]:
        print(f"pnl {row[0]:8.2f} trades {row[1]:3d} dd {row[2]:.3f} | fast {row[3]} slow {row[4]} stop {row[5]} take {row[6]} trail {row[7]}")
