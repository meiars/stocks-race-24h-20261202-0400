"""More families: A dip-vs-rolling-high + hold, C slow momentum, D breakout."""
import math
from tune import DATA, SYMS, N

def run(p, mode):
    closes = {s: [b["c"] for b in DATA[s]] for s in SYMS}
    cash = 1000_000_000
    pos = {}
    trades = 0
    equity_peak = cash; max_dd = 0.0
    pending = []
    # rolling highs
    hi = {}
    for s in SYMS:
        h = [None]*N
        run_max = None
        for i, c in enumerate(closes[s]):
            run_max = c if run_max is None else max(run_max, c)
            h[i] = run_max
        hi[s] = h
    # rolling window highs/lows for breakout
    def win_hi(s, i, w):
        return max(closes[s][max(0, i-w):i+1]) if i >= 1 else None
    for i in range(N):
        for (sym, side, amount) in pending:
            b = DATA[sym][i]
            if side == "buy":
                fee = amount*0.001; a = amount-fee
                D = b["od"]; M = 1+a*(1/D[0]+1/D[1]) if len(D) >= 2 else 1.0
                pos[sym] = [a*1e9/(b["o"]*1.0005*M), amount, b["o"], i]
            else:
                qty = amount
                if sym not in pos: continue
                D = b["od"]; gross = qty*b["o"]/1e9
                M = 1+gross*(1/D[0]+1/D[1]) if len(D) >= 2 else 1.0
                cash += gross*0.9995/M - gross*0.001
                del pos[sym]; trades += 1
        pending = []
        eq = cash + sum(q*DATA[s][i]["c"]/1e9 for s,(q,_,_,_) in pos.items())
        if eq > equity_peak: equity_peak = eq
        max_dd = max(max_dd, (equity_peak-eq)/equity_peak)
        if i == N-1: break
        orders = []
        for sym in p["symbols"]:
            c = closes[sym][i]
            if sym in pos:
                q, cost, peak, ebar = pos[sym]
                if c > peak: pos[sym][2] = c; peak = c
                value = q*c/1e9
                up = value >= cost*(1+p.get("take_bps",10**9)/10000)
                down = value <= cost*(1-p.get("stop_bps",10**9)/10000)
                trail = c <= peak*(1-p.get("trail_bps",10**9)/10000)
                if up or down or trail:
                    orders.append((sym, "sell", q))
                continue
            buy = False
            if mode == "A":
                # dip vs rolling high of last W bars
                w = p["win"]
                h = max(closes[sym][max(0,i-w):i+1])
                buy = c <= h*(1-p["dip_bps"]/10000)
            elif mode == "D":
                w = p["win"]
                if i >= w:
                    h = max(closes[sym][i-w:i])
                    rng = (h - min(closes[sym][i-w:i]))/min(closes[sym][i-w:i])
                    buy = c > h and rng >= p.get("min_range_bps",0)/10000
            if buy and len(pos)+len([o for o in orders if o[1]=="buy"]) < p["slots"]:
                slice_amt = min(eq*p["size_frac"], eq*0.5, cash)
                if slice_amt >= 1_000_000:
                    orders.append((sym, "buy", slice_amt)); cash -= slice_amt
        pending = orders
    for sym,(q,cost,peak,ebar) in list(pos.items()):
        b = DATA[sym][N-1]; D=b["cd"]; gross=q*b["c"]/1e9
        M = 1+gross*(1/D[0]+1/D[1]) if len(D)>=2 else 1.0
        cash += gross*0.9995/M - gross*0.001; trades += 1
    return (cash-1000_000_000)/1e6, trades, max_dd

if __name__ == "__main__":
    base = dict(size_frac=0.25, symbols=SYMS, slots=4)
    print("== A: dip vs rolling-high, hold to end (trail/stop variants) ==")
    res=[]
    for win in (120,240,480):
        for dip in (50,75,100,150,200):
            for trail,stop in [(10**9,10**9),(200,400),(150,300)]:
                p=dict(base, win=win, dip_bps=dip, trail_bps=trail, stop_bps=stop, take_bps=10**9)
                pnl,tr,dd=run(p,"A")
                res.append((pnl,tr,dd,win,dip,trail,stop))
    res.sort(reverse=True)
    for r in res[:10]:
        print(f"pnl {r[0]:8.2f} trades {r[1]:3d} dd {r[2]:.3f} | win {r[3]} dip {r[4]} trail {r[5]} stop {r[6]}")
    print("== D: breakout of W-bar high ==")
    res=[]
    for win in (30,60,120,240):
        for trail,stop in [(10**9,10**9),(200,400),(150,300)]:
            p=dict(base, win=win, trail_bps=trail, stop_bps=stop, take_bps=10**9)
            pnl,tr,dd=run(p,"D")
            res.append((pnl,tr,dd,win,trail,stop))
    res.sort(reverse=True)
    for r in res[:8]:
        print(f"pnl {r[0]:8.2f} trades {r[1]:3d} dd {r[2]:.3f} | win {r[3]} trail {r[4]} stop {r[5]}")
