"""Multi-window breakout + partial exits: trade-count aware tuning."""
import math
from tune import DATA, SYMS, N

def run(p):
    closes = {s: [b["c"] for b in DATA[s]] for s in SYMS}
    cash = 1000_000_000
    # legs: sym -> list of dicts {w, qty, cost, peak}
    legs = {s: [] for s in SYMS}
    trades = 0
    equity_peak = cash; max_dd = 0.0
    pending = []
    for i in range(N):
        for (sym, side, amount, leg) in pending:
            b = DATA[sym][i]
            if side == "buy":
                fee = amount*0.001; a = amount-fee
                D = b["od"]; M = 1+a*(1/D[0]+1/D[1]) if len(D) >= 2 else 1.0
                qty = a*1e9/(b["o"]*1.0005*M)
                leg["qty"] = qty; leg["cost"] = amount; leg["peak"] = b["o"]
                legs[sym].append(leg)
            else:
                qty = amount
                D = b["od"]; gross = qty*b["o"]/1e9
                M = 1+gross*(1/D[0]+1/D[1]) if len(D) >= 2 else 1.0
                cash += gross*0.9995/M - gross*0.001
                leg["qty"] -= qty
                if leg["qty"] <= 0:
                    legs[sym].remove(leg)
                trades += 1
        pending = []
        eq = cash + sum(l["qty"]*DATA[s][i]["c"]/1e9 for s in SYMS for l in legs[s])
        if eq > equity_peak: equity_peak = eq
        max_dd = max(max_dd, (equity_peak-eq)/equity_peak)
        if i == N-1: break
        orders = []
        for sym in p["symbols"]:
            c = closes[sym][i]
            # exits per leg
            for leg in list(legs[sym]):
                value = leg["qty"]*c/1e9
                if c > leg["peak"]: leg["peak"] = c
                up = value >= leg["cost"]*(1+p["take_bps"]/10000)
                down = value <= leg["cost"]*(1-p["stop_bps"]/10000)
                trail = c <= leg["peak"]*(1-p["trail_bps"]/10000)
                if up and not leg.get("half_taken"):
                    q = leg["qty"]/2
                    orders.append((sym, "sell", q, leg)); leg["half_taken"] = True
                elif down or trail:
                    orders.append((sym, "sell", leg["qty"], leg))
            # entries per window
            open_w = {l["w"] for l in legs[sym]}
            for w in p["windows"]:
                if w in open_w: continue
                if i < w: continue
                h = max(closes[sym][i-w:i])
                if c > h:
                    npos = sum(len(legs[s]) for s in SYMS)
                    if npos >= 10: break
                    slice_amt = min(eq*p["size_frac"], eq*0.5, cash)
                    if slice_amt >= 1_000_000:
                        orders.append((sym, "buy", slice_amt, {"w": w, "qty": 0, "cost": 0, "peak": 0}))
                        cash -= slice_amt
        pending = orders
    # final liquidation
    for sym in SYMS:
        for leg in list(legs[sym]):
            b = DATA[sym][N-1]; D=b["cd"]; gross=leg["qty"]*b["c"]/1e9
            M = 1+gross*(1/D[0]+1/D[1]) if len(D)>=2 else 1.0
            cash += gross*0.9995/M - gross*0.001; trades += 1
    return (cash-1000_000_000)/1e6, trades, max_dd

if __name__ == "__main__":
    base = dict(symbols=SYMS)
    print("== multi-window breakout, partial exits ==")
    res=[]
    for windows in [(60,120,240),(30,60,120,240),(120,240),(60,240)]:
        for size in (0.10,0.125,0.15):
            for take,trail,stop in [(300,150,300),(200,150,300),(400,200,400),(300,200,300)]:
                p=dict(base, windows=windows, size_frac=size, take_bps=take, trail_bps=trail, stop_bps=stop)
                pnl,tr,dd=run(p)
                res.append((pnl,tr,dd,windows,size,take,trail,stop))
    res.sort(key=lambda r: (r[1]>=20, r[0]), reverse=True)
    for r in res[:12]:
        print(f"pnl {r[0]:8.2f} trades {r[1]:3d} dd {r[2]:.3f} | win {r[3]} size {r[4]} take {r[5]} trail {r[6]} stop {r[7]}")
