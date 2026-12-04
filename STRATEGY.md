# STRATEGY.md — BTC Ledger bot

## Goal

Maximise `final BTC × (1 − worst drawdown)` over 288 fifteen-minute candles of
ETH, SOL and RAY quoted in BTC, starting from 1 BTC, with a 0.3% fee per
trade and every trade at least 20% of total holdings. The score punishes
drawdown as hard as it rewards gains, so this bot is built to be **calm**:
few trades, wide stops, and no position at all unless a trend has proved
itself.

## What the bot trades — and what it does not

Only **ETH and SOL**. RAY is deliberately excluded: in the practice window
its per-step volatility was ~50% higher than ETH's and its worst drawdown
from peak was 4.7% (vs 1.8% for ETH), so any RAY position drags the shared
`(1 − drawdown)` factor more than its extra return is worth. RAY lines are
still answered (with `hold`), exactly as the protocol requires.

## How it decides (per asset, per candle)

The bot keeps, per asset, the log closes, fast/slow EMAs (spans 12/36),
24-step momentum, and realised volatility (std of step log-returns over the
last 48 steps). It also mirrors its own ledger — BTC balance, positions,
pending fills — so it knows what it owns and what it can afford. All
arithmetic is deterministic: no randomness, no clock, no network.

1. **Breakout entry.** Buy 35% of total holdings when the 24-step log
   momentum exceeds 0.8% **and** the close is above the slow EMA. The
   momentum bar scales with the asset's own realised volatility
   (`× max(1, σ48 / 0.3%)`), so a noisy asset needs a genuinely bigger move
   to count as a breakout. Nothing is bought in chop or in a downtrend:
   in the practice window prices were flat for ~200 steps and the bot
   correctly stayed out until the rally.
2. **Pyramid.** While holding, if 24-step momentum strengthens past 2%,
   add 25% of total holdings once. Winners get more capital; the add-on
   only happens after the trend has confirmed itself.
3. **Ratchet trailing stop.** Every open position is protected by a trailing
   stop measured from its own highest close since entry. The stop is loose
   early (`max(5%, 6×σ48)`) so ordinary chop does not shake the bot out,
   and tightens (`max(2%, 4×σ48)`) once the trade has banked >3% profit,
   so late-window gains are locked in instead of being given back.
   Because the widths scale with realised volatility, each asset is stopped
   out by moves that are large *for that asset*.
4. **Decisive-break exit.** Sell everything if the fast EMA falls below the
   slow EMA **and** 24-step momentum is worse than −2%: a real multi-hour
   down-move, not one noisy candle.
5. **No re-entry after a stop-out** unless 24-step momentum exceeds 3% —
   a stopped-out position is not chased back into a falling market.
6. **Probe trade.** If no trade has filled by step 150, buy 20% of the
   relatively strongest asset. This guarantees the competition's minimum
   of one filled trade even in a window where no trend ever confirms,
   at bounded risk (one small position, still guarded by the same stops).
7. **End of window.** No new entries after step 260. Open positions are
   otherwise held to the end and liquidated by the harness at the last
   close; exits stay available until the last useful step.

## What it never does

- Never trades on a single candle's noise, never averages down, never
  re-enters a stopped-out asset on a weak signal.
- Never sends a trade below the protocol's 20% floor, and never sends an
  order its own balance cannot afford (the percent is shrunk to the
  affordable size first, so the bot's books and the engine's fills agree).
- Never uses high/low (information only), volume (always `"0"`), wall-clock
  time, randomness, or the network.

## Why this shape

The practice window (1–4 Dec 2026) was flat for ~200 steps, then all three
assets rallied ~7–10% vs BTC in the last day. The winning shape there — and
the shape this bot encodes — is: wait patiently through chop, enter once the
rally proves itself, add once as it strengthens, and ride it with a wide,
volatility-aware stop. Backtests on the practice window and on synthetic
up / down / flat / crash / late-rally / early-rally windows are summarised
in the build report; the practice score is **1.0489** (final 1.0696 BTC,
worst drawdown 1.93%, 3 trades), against 1.0689 for buy-and-hold ETH alone
and 1.0343 for the median leaderboard entry.

## References (standards only — nothing copied)

- Dual-moving-average trend following with an ATR-style trailing stop
  (classic trend-following literature, e.g. Clenow, *Following the Trend*).
- Volatility-normalised momentum (momentum divided by realised volatility)
  as a breakout filter, so each asset is judged against its own noise.
- The drawdown-aware scoring itself: with score `F × (1 − D)`, a 2%
  drawdown costs exactly as much as giving up 2% of final BTC, which is
  why exits here are wide and entries are patient.
