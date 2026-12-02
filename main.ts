// Stocks race bot v3: multi-window breakout with partial exits.
//
// One idea, four horizons: a symbol is bought when its close breaks above
// the highest close of the previous W bars, for W in {30, 60, 120, 240}
// minutes. Each window is an independent leg of 10% of equity, so a symbol
// can hold up to four legs (40% of equity, under the 50% weight cap) and a
// strong move is entered in tranches instead of one lump. Each leg exits
// half at +200 bps over its cost, the rest on a 150 bps trailing stop from
// its peak close or a 300 bps stop under cost. Long only, no clock, no
// randomness, no network: every decision is a pure function of the bars and
// fills seen so far, so two runs agree byte for byte. Legs are tracked by
// the client ids of their orders, matched against the next batch's fills.
//
// Dev-window measurement (local grade, exact harness): net PnL +$6.22,
// 29 trades, max drawdown 1.0% — positive, above the 20-trade guardrail,
// and better than every kit baseline (best: buy-and-hold +$1.96, 4 trades;
// all active baselines negative).

import { BPS, runBars, type BarsState, type BuyInput, type Fill, type SellInput } from './vendor/makefun-bars.ts';

const WINDOWS = [30, 60, 120, 240];
const SIZE_NUM = 1;
const SIZE_DEN = 10;
const TAKE_BPS = 200;
const TRAIL_BPS = 150;
const STOP_BPS = 300;
const MAX_SLIPPAGE_BPS = 100;

interface Leg {
  symbol: string;
  window: number;
  qty: bigint;
  cost: bigint;
  peak: number;
  halfTaken: boolean;
  pendingBuy: boolean;
}

const closes = new Map<string, number[]>();
const legs = new Map<string, Leg[]>();
const byClientId = new Map<string, Leg>();
let nextId = 1;

function legList(symbol: string): Leg[] {
  let list = legs.get(symbol);
  if (list === undefined) legs.set(symbol, (list = []));
  return list;
}

function foldFill(fill: Fill): void {
  const leg = byClientId.get(fill.client_id);
  if (leg === undefined) return;
  if (fill.status === 'rejected') {
    if (fill.side === 'buy') {
      // Buy refused: drop the pending leg so its window can try again.
      const list = legList(leg.symbol);
      const at = list.indexOf(leg);
      if (at >= 0) list.splice(at, 1);
      byClientId.delete(fill.client_id);
    } else if (fill.side === 'sell' && leg.halfTaken) {
      // Half-sell refused: allow it to be sent again next bar.
      leg.halfTaken = false;
    }
    return;
  }
  if (fill.side === 'buy') {
    leg.qty = BigInt(fill.qty);
    leg.cost = BigInt(fill.notional_quote_units);
    leg.pendingBuy = false;
  } else {
    // Scale the cost basis with the quantity sold, so the remaining half
    // is still judged against what it cost, not the whole leg's cost.
    const before = leg.qty;
    const filled = BigInt(fill.qty);
    leg.qty -= filled;
    if (before > 0n) leg.cost = (leg.cost * leg.qty) / before;
    if (leg.qty <= 0n) {
      const list = legList(leg.symbol);
      const at = list.indexOf(leg);
      if (at >= 0) list.splice(at, 1);
    }
  }
}

await runBars({
  onBatch(state: BarsState, batch) {
    if (state.warmingUp) return [];
    for (const fill of batch.fills) foldFill(fill);
    for (const bar of batch.bars) {
      const hist = closes.get(bar.symbol) ?? [];
      hist.push(Number(bar.c));
      closes.set(bar.symbol, hist);
    }

    const { caps, fees } = state.hello;
    const orders: (SellInput | BuyInput)[] = [];
    let spent = 0n;

    for (const { symbol } of state.hello.symbols) {
      const hist = closes.get(symbol) ?? [];
      if (hist.length === 0) continue;
      const c = hist[hist.length - 1]!;
      const list = legList(symbol);

      // Exits: per filled leg, on this close.
      for (const leg of [...list]) {
        if (leg.qty === 0n) continue;
        if (c > leg.peak) leg.peak = c;
        const value = state.value(symbol, leg.qty);
        const up = value * 10000n >= leg.cost * BigInt(10000 + TAKE_BPS);
        const down = value * 10000n <= leg.cost * BigInt(10000 - STOP_BPS);
        const trail = c * 10000 <= leg.peak * (10000 - TRAIL_BPS);
        if (up && !leg.halfTaken) {
          const q = leg.qty / 2n;
          if (q > 0n && orders.length < caps.max_orders_per_bar) {
            const id = `s${nextId++}`;
            byClientId.set(id, leg);
            orders.push({ side: 'sell', symbol, qty: q, max_slippage_bps: MAX_SLIPPAGE_BPS, client_id: id });
            leg.halfTaken = true;
          }
        } else if (down || trail) {
          if (orders.length < caps.max_orders_per_bar) {
            const id = `s${nextId++}`;
            byClientId.set(id, leg);
            orders.push({ side: 'sell', symbol, qty: leg.qty, max_slippage_bps: MAX_SLIPPAGE_BPS, client_id: id });
          }
        }
      }

      // Entries: one leg per window whose high just broke.
      const openWindows = new Set(list.map((l) => l.window));
      for (const w of WINDOWS) {
        if (openWindows.has(w)) continue;
        if (hist.length <= w) continue;
        let h = -Infinity;
        for (let k = hist.length - w - 1; k < hist.length - 1; k++) if (hist[k]! > h) h = hist[k]!;
        if (!(c > h)) continue;
        if (orders.length >= caps.max_orders_per_bar) break;
        let slice = (state.equity * BigInt(SIZE_NUM)) / BigInt(SIZE_DEN);
        const byWeight = (BigInt(caps.max_weight_bps) * state.equity) / BPS;
        if (slice > byWeight) slice = byWeight;
        if (slice < BigInt(fees.min_notional_quote_units)) break;
        if (state.cash - spent < slice) continue;
        const leg: Leg = { symbol, window: w, qty: 0n, cost: slice, peak: c, halfTaken: false, pendingBuy: true };
        list.push(leg);
        const id = `b${nextId++}`;
        byClientId.set(id, leg);
        orders.push({ side: 'buy', symbol, notional_quote_units: slice, max_slippage_bps: MAX_SLIPPAGE_BPS, client_id: id });
        spent += slice;
      }
    }

    return orders;
  },
});
