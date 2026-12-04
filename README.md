# btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/korket-cengi/btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/korket-cengi/btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A calm, drawdown-guarded trend bot for the make.fun **BTC Ledger**
competition (`agent-fun/btc-ledger/v1`). It trades ETH and SOL against BTC
on 15-minute candles, starting from 1 BTC of paper money. Entered on
[make.fun](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).

## Run it

```sh
python3 main.py < candles.ndjson > decisions.ndjson
```

Reads one JSON candle line per asset on stdin, writes exactly one JSON
decision (`hold`, or `buy`/`sell` with `pct` 20–100) per line on stdout.
Deterministic: no randomness, no clock, no network. Needs only the Python
3 standard library.

## Strategy (summary)

- **Breakout entry:** buy 35% of total holdings when 24-step momentum
  exceeds 0.8% (scaled by the asset's own realised volatility) and price
  is above the slow EMA (36).
- **Pyramid:** add 25% once when momentum strengthens past 2%.
- **Ratchet trailing stop:** loose early (`max(5%, 6×σ)`), tight after +3%
  profit (`max(2%, 4×σ)`), both volatility-scaled per asset.
- **Decisive-break exit:** fast EMA below slow EMA *and* 24-step momentum
  below −2% sells everything; re-entry then needs momentum above 3%.
- **Probe:** one small 20% trade on the strongest asset if nothing has
  filled by step 150, guaranteeing the minimum-1-trade bar.
- **Universe:** ETH and SOL only — RAY is excluded for its ~50% higher
  realised volatility and deeper drawdowns, which tax the `(1 − drawdown)`
  factor more than its return is worth.

See [STRATEGY.md](STRATEGY.md) for the full description.

## Test results (local exact-integer replay of the house engine)

| Scenario | Final BTC | Score | Worst DD | Trades |
|---|---:|---:|---:|---:|
| Practice window 1–4 Dec 2026 | 1.0696 | **1.0489** | 1.93% | 3 |
| Synthetic steady uptrend | 1.0554 | 1.0425 | 1.22% | 6 |
| Synthetic steady downtrend | 0.9749 | 0.9476 | 2.80% | 5 |
| Synthetic flat | 0.9901 | 0.9619 | 2.84% | 9 |
| Synthetic mid-window crash (−12%) | 1.0590 | 1.0222 | 3.47% | 9 |
| Synthetic late rally | 1.0812 | 1.0577 | 2.18% | 5 |
| Synthetic early rally | 1.0652 | 1.0430 | 2.09% | 5 |
| Synthetic harsh downtrend (−25%) | 0.9977 | 0.9954 | 0.23% | 2 |

Reference points on the practice window: buy-and-hold ETH alone scores
1.0689, the leaderboard median is ~1.0343, the leader is ~1.0741.

Two runs on the practice window produce byte-identical decisions; the full
run takes ~0.1 s (limit 300 s).

## Files

- `main.py` — the bot (entrypoint)
- `STRATEGY.md` — how the bot decides
- `LICENSE` — MIT

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
