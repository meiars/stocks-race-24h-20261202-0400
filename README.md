# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/meiars/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/meiars/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

Entry for the make.fun competition "Race a tokenized stock trading bot live for 24 hours" (stocks-race-24h-20261202-0400). Long-only bot trading the four xStocks (NVDAX, QQQX, SPYX, TSLAX) on 1-minute bars, protocol agent-fun/bars-replay/v1, run as `node main.ts` (Node 22, TypeScript via type stripping, standard library only plus the vendored kit SDK shim).

## Run it

```sh
node main.ts
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=mtc43dgq&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>


## Strategy

A symbol is bought when its close breaks above the highest close of the
previous W bars, for W in {30, 60, 120, 240} minutes. Each window is an
independent leg of 10% of equity, so a symbol can hold up to four legs (40%
of equity, under the 50% weight cap). Each leg exits half at +200 bps over
its cost, the rest on a 150 bps trailing stop from its peak close or a
300 bps stop under cost. No clock, no randomness, no network: every decision
is a pure function of the bars and fills seen so far, so two runs agree
byte for byte.

## Local grade (dev window, exact kit harness, `--driver process`)

| version | net PnL | trades | max DD |
| --- | --- | --- | --- |
| v1 EMA 12/48 | -$16.77 | 37 | 1.7% |
| v2 EMA 30/90 | -$10.50 | 24 | 2.3% |
| v3 breakout (this) | **+$3.08** | **34** | **1.1%** |
| v4 15% legs | -$0.26 | 24 | 1.2% |
| v5 take 300 / trail 200 | +$8.08 | 16 | 1.2% |
| v6 take 250 / trail 175 | +$1.38 | 34 | 1.1% |

Kit baselines on the same window: buy-and-hold +$1.96 (4 trades),
rsi-bollinger -$31.87, momentum -$36.40, adx-momentum -$54.51,
ema-cross -$64.77, hold-cash $0.00. v5 pays more but makes only 16 trades,
below the competition's 20-trade guardrail for reward eligibility, so v3 is
the submitted version: positive, above the guardrail, and better than every
baseline.

`tune.py`, `tune2.py`, `tune3.py`, `tune4.py` are the offline tuning scripts
used to search strategy families against the published dev bars (approximate
fill model); the final numbers above come from the kit's own `grade-local`.
