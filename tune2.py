"""Variant strategies for stocks-race, same fill model as tune.py."""
import gzip, json, math
from tune import DATA, SYMS, N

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

def rsi_series(closes, n=14):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [max(closes[i] - closes[i-1], 0) for i in range(1, n+1)]
    losses = [max(closes[i-1] - closes[i], 0) for i in range(1, n+1)]
    g = sum(gains) / n; l = sum(losses) / n
    out[n] = 50.0 if g + l == 0 else 100 * g / (g + l)
    for i in range(n+1, len(closes)):
        ch = closes[i] - closes[i-1]
        g = (g * (n-1) + max(ch, 0)) / n
        l = (l * (n-1) + max(-ch, 0)) / n
        out[i] = 50.0 if g + l == 0 else 100 * g / (g + l)
    return out

def bb(closes, n=20, k=2):
    lo = [None]*len(closes); mid=[None]*len(closes); hi=[None]*len(closes)
    for i in range(n-1, len(closes)):
        w = closes[i-n+1:i+1]
        m = sum(w)/n
        var = sum((x-m)**2 for x in w)/n
        sd = math.sqrt(var)
        mid[i]=m; lo[i]=m-k*sd; hi[i]=m+k*sd
    return lo, mid, hi

def run(p, mode):
    closes = {s: [b["c"] for b in DATA[s]] for s in SYMS}
    rsi = {s: rsi_series(closes[s], p.get("rsi_n", 14)) for s in SYMS}
    bbands = {s: bb(closes[s], p.get("bb_n", 20), p.get("bb_k", 2.0)) for s in SYMS}
    emas = {s: (ema_series(closes[s], p.get("fast", 30)), ema_series(closes[s], p.get("slow", 90))) for s in SYMS}
    cash = 1000_000_000
    pos = {}
    trades = 0
    equity_peak = cash; max_dd = 0.0
    pending = []
    for i in range(N):
        for (sym, side, amount) in pending:
            b = DATA[sym][i]
            if side == "buy":
                fee = amount * 0.001; a = amount - fee
                D = b["od"]; M = 1 + a*(1/D[0]+1/D[1]) if len(D) >= 2 else 1.0
                fill_price = b["o"]*1.0005*M
                pos[sym] = [a*1e9/fill_price, amount, b["o"], i]
            else:
                qty = amount
                if sym not in pos: continue
                D = b["od"]; gross = qty*b["o"]/1e9
                M = 1 + gross*(1/D[0]+1/D[1]) if len(D) >= 2 else 1.0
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
                exit_sig = False
                if mode == "mr":
                    lo, mid, hi = bbands[sym]
                    r = rsi[sym][i]
                    exit_sig = (mid[i] is not None and c >= mid[i]) or (r is not None and r >= p.get("rsi_exit", 60))
                elif mode == "diphold":
                    exit_sig = c <= peak*(1-p.get("trail_bps",150)/10000)
                up = value >= cost*(1+p.get("take_bps",10**9)/10000)
                down = value <= cost*(1-p.get("stop_bps",10**9)/10000)
                if exit_sig or up or down:
                    orders.append((sym, "sell", q))
                continue
            if mode == "mr":
                lo, mid, hi = bbands[sym]
                r = rsi[sym][i]
                if (lo[i] is not None and c < lo[i] and r is not None and r < p.get("rsi_entry", 30)
                        and len(pos)+len([o for o in orders if o[1]=="buy"]) < p["slots"]):
                    slice_amt = min(eq*p["size_frac"], eq*0.5, cash)
                    if slice_amt >= 1_000_000:
                        orders.append((sym, "buy", slice_amt)); cash -= slice_amt
            elif mode == "diphold":
                fast, slow = emas[sym]
                if slow[i] is None: continue
                dip = c <= slow[i]*(1-p.get("dip_bps",100)/10000)
                if dip and len(pos)+len([o for o in orders if o[1]=="buy"]) < p["slots"]:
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
    print("== mean reversion (RSI/BB) ==")
    res=[]
    for rsi_e in (25,30,35):
        for rsi_x in (55,60,65):
            for take,stop in [(150,150),(300,200),(10000,150),(10000,300)]:
                p=dict(base, rsi_entry=rsi_e, rsi_exit=rsi_x, take_bps=take, stop_bps=stop)
                pnl,tr,dd=run(p,"mr")
                res.append((pnl,tr,dd,rsi_e,rsi_x,take,stop))
    res.sort(reverse=True)
    for r in res[:8]:
        print(f"pnl {r[0]:8.2f} trades {r[1]:3d} dd {r[2]:.3f} | rsi<{r[3]} exit>{r[4]} take {r[5]} stop {r[6]}")
    print("== dip-buy-hold (buy X bps under EMA slow, trail exit) ==")
    res=[]
    for slow in (120,240,360):
        for dip in (50,100,150,200):
            for trail in (100,150,250):
                p=dict(base, slow=slow, dip_bps=dip, trail_bps=trail, take_bps=10**9, stop_bps=10**9)
                pnl,tr,dd=run(p,"diphold")
                res.append((pnl,tr,dd,slow,dip,trail))
    res.sort(reverse=True)
    for r in res[:8]:
        print(f"pnl {r[0]:8.2f} trades {r[1]:3d} dd {r[2]:.3f} | slow {r[3]} dip {r[4]} trail {r[5]}")
