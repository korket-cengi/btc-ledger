#!/usr/bin/env python3
"""BTC Ledger bot — original trend follower with drawdown guards.

Protocol: agent-fun/btc-ledger/v1. Reads one JSON candle line per asset
(ETH, SOL, RAY, quoted in pBTC) on stdin, answers exactly one JSON decision
per line on stdout. Deterministic: no randomness, no clock, no network.

Idea (see STRATEGY.md): ride an alt/BTC uptrend only while it is confirmed
by strong 24-step momentum (scaled by the asset's own realised volatility)
plus price above the slow EMA; protect every open position with a
volatility-scaled ratchet trailing stop; never chase a downtrend. One small
probe trade late in the window guarantees the minimum-1-trade bar when no
trend ever confirms.
"""
import json
import math
import os
import sys

ASSETS = tuple(a for a in os.environ.get("LEDGER_ASSETS", "ETH,SOL").split(",") if a)
REQUIRE_EMA = os.environ.get("LEDGER_REQUIRE_EMA", "0") == "1"


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Tunable parameters (defaults = values chosen after backtesting).
FAST_SPAN = _env_int("LEDGER_FAST", 12)
SLOW_SPAN = _env_int("LEDGER_SLOW", 36)
MOM_N = _env_int("LEDGER_MOM_N", 6)            # momentum lookback (steps)
MOM_MIN = _env_float("LEDGER_MOM_MIN", 0.001)  # min 6-step log return to enter
ENTRY_MODE = os.environ.get("LEDGER_ENTRY_MODE", "breakout")  # xover|breakout
MOM_ENTRY_N = _env_int("LEDGER_MOM_ENTRY_N", 24)
MOM_ENTRY_MIN = _env_float("LEDGER_MOM_ENTRY_MIN", 0.008)
VOL_ENTRY = os.environ.get("LEDGER_VOL_ENTRY", "1") == "1"  # scale entry bar by realized vol
EXIT_MODE = os.environ.get("LEDGER_EXIT_MODE", "ratchet")     # soft|ratchet
VOL_TRAIL = os.environ.get("LEDGER_VOL_TRAIL", "1") == "1"  # scale trail by realized vol
TRAIL_LOOSE = _env_float("LEDGER_TRAIL_LOOSE", 0.05)
TRAIL_TIGHT = _env_float("LEDGER_TRAIL_TIGHT", 0.02)
TRAIL_LOOSE_K = _env_float("LEDGER_TRAIL_LOOSE_K", 6.0)  # × sigma48
TRAIL_TIGHT_K = _env_float("LEDGER_TRAIL_TIGHT_K", 4.0)  # × sigma48
TRAIL_PROFIT = _env_float("LEDGER_TRAIL_PROFIT", 0.03)
MAX_ENTRIES = _env_int("LEDGER_MAX_ENTRIES", 3)  # 0 = unlimited
CORE_PCT = _env_int("LEDGER_CORE_PCT", 0)        # early core position (0 = off; hurt robustness in tests)
CORE_STEP = _env_int("LEDGER_CORE_STEP", 30)
CORE_MOM_MIN = _env_float("LEDGER_CORE_MOM_MIN", -0.01)
PYRAMID_PCT = _env_int("LEDGER_PYRAMID_PCT", 25)  # add-on buy once trend confirms
PYRAMID_MIN = _env_float("LEDGER_PYRAMID_MIN", 0.02)  # mom24 needed to pyramid
REENTRY_MIN = _env_float("LEDGER_REENTRY_MIN", 0.03)  # mom24 needed to re-enter after a stop-out
TRAIL = _env_float("LEDGER_TRAIL", 0.05)        # legacy single trail (soft mode)
BUY_PCT = _env_int("LEDGER_BUY_PCT", 35)       # % of total holdings per entry
SIZE_MODE = os.environ.get("LEDGER_SIZE_MODE", "equal")  # equal|ranked
COOLDOWN = _env_int("LEDGER_COOLDOWN", 12)     # steps before re-entry after exit
PROBE_STEP = _env_int("LEDGER_PROBE_STEP", 150)
LAST_ENTRY_STEP = _env_int("LEDGER_LAST_ENTRY", 260)
DD_GUARD = _env_float("LEDGER_DD_GUARD", 1.0)  # portfolio equity drawdown brake (1.0 = off)
WARMUP = _env_int("LEDGER_WARMUP", 30)


class AssetState:
    def __init__(self):
        self.closes = []          # log closes
        self.returns = []         # step log returns (for realized volatility)
        self.ema_fast = None
        self.ema_slow = None
        self.position = 0.0       # asset units held (float, internal estimate)
        self.pending_buy = 0.0    # BTC committed, fills at next open
        self.pending_sell = 0.0   # asset units to sell, fills at next open
        self.peak = None          # highest log close since entry
        self.entry_log = None     # log price at fill
        self.entries = 0
        self.core_done = False
        self.exited_once = False
        self.pyramided = False
        self.cooldown = 0
        self.last_close = None    # pBTC per unit (float)

    def update_ema(self, logc):
        if self.closes:
            self.returns.append(logc - self.closes[-1])
            if len(self.returns) > 48:
                self.returns.pop(0)
        self.closes.append(logc)
        a_f = 2.0 / (FAST_SPAN + 1)
        a_s = 2.0 / (SLOW_SPAN + 1)
        self.ema_fast = logc if self.ema_fast is None else a_f * logc + (1 - a_f) * self.ema_fast
        self.ema_slow = logc if self.ema_slow is None else a_s * logc + (1 - a_s) * self.ema_slow

    def sigma48(self):
        """Realized per-step volatility over the last 48 steps."""
        if len(self.returns) < 12:
            return 0.004
        m = sum(self.returns) / len(self.returns)
        var = sum((r - m) ** 2 for r in self.returns) / len(self.returns)
        return max(0.002, math.sqrt(var))

    def momentum(self, n):
        if len(self.closes) <= n:
            return 0.0
        return self.closes[-1] - self.closes[-1 - n]

    def bullish(self):
        if len(self.closes) < WARMUP:
            return False
        if ENTRY_MODE == "breakout":
            # decisive breakout: strong multi-hour momentum + above slow trend;
            # a re-entry after being stopped out needs a stronger signal.
            # The momentum bar scales with the asset's own realized volatility,
            # so a noisy asset needs a bigger move to count as a breakout.
            threshold = REENTRY_MIN if self.exited_once else MOM_ENTRY_MIN
            if VOL_ENTRY:
                threshold *= max(1.0, self.sigma48() / 0.003)
            ok = (self.momentum(MOM_ENTRY_N) > threshold
                  and self.closes[-1] > self.ema_slow)
            if REQUIRE_EMA:
                ok = ok and self.ema_fast > self.ema_slow and self.momentum(12) > 0.003
            return ok
        return (self.ema_fast > self.ema_slow
                and self.closes[-1] > self.ema_slow
                and self.momentum(MOM_N) > MOM_MIN)

    def bearish(self):
        if len(self.closes) < WARMUP:
            return False
        return self.ema_fast < self.ema_slow

    def trail_hit(self, logc):
        """Ratchet trailing stop: loose while the trade is young, tight once
        it has banked real profit, so late-window gains are locked in.
        Widths scale with the asset's own realized volatility, so a noisy
        asset is not stopped out by its own ordinary chop."""
        if self.peak is None or self.entry_log is None:
            return False
        if VOL_TRAIL:
            sig = self.sigma48()
            loose = max(TRAIL_LOOSE, TRAIL_LOOSE_K * sig)
            tight = max(TRAIL_TIGHT, TRAIL_TIGHT_K * sig)
        else:
            loose, tight = TRAIL_LOOSE, TRAIL_TIGHT
        if EXIT_MODE == "ratchet":
            profit = self.peak - self.entry_log
            trail = tight if profit > math.log1p(TRAIL_PROFIT) else loose
        else:
            trail = TRAIL
        return logc < self.peak - math.log1p(trail)


def main():
    states = {a: AssetState() for a in ASSETS}
    btc = 1.0                    # BTC balance (internal estimate, BTC units)
    step = -1                    # 15-minute step index
    filled_trades = 0
    equity_peak = 1.0
    probe_done = False

    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            asset = msg["asset"]
            close = int(msg["close"])
            open_p = int(msg["open"])
        except (ValueError, KeyError, TypeError):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        if asset not in states:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        st = states[asset]
        if asset == ASSETS[0]:
            step += 1
            for s in states.values():
                if s.cooldown > 0:
                    s.cooldown -= 1

        # --- settle fills from the previous step at this candle's open ---
        if st.pending_buy > 0.0:
            spend = st.pending_buy
            qty = (spend * 0.997) * 1e12 / open_p
            if qty > 0:
                btc -= spend
                st.position += qty  # qty is already whole asset units
                st.entry_log = math.log(open_p)
                st.peak = math.log(close)
                st.entries += 1
                filled_trades += 1
            st.pending_buy = 0.0
        if st.pending_sell > 0.0:
            qty = min(st.pending_sell, st.position)
            if qty > 0:
                btc += (qty * open_p / 1e12) * 0.997
                st.position -= qty
                filled_trades += 1
            st.pending_sell = 0.0
            if st.position <= 0:
                st.position = 0.0
                st.peak = None
                st.entry_log = None
                st.exited_once = True
                st.pyramided = False
                if step < 150:
                    # early exit: the core may be rebuilt, it was not a trend call
                    st.core_done = False

        logc = math.log(close)
        st.last_close = float(close)
        st.update_ema(logc)
        if st.position > 0 and st.peak is not None and logc > st.peak:
            st.peak = logc

        # --- portfolio equity estimate (BTC balance + positions at latest closes) ---
        equity = btc
        for a, s in states.items():
            if s.position > 0 and s.last_close is not None:
                equity += s.position * s.last_close / 1e12
        if equity > equity_peak:
            equity_peak = equity
        dd_brake = equity < equity_peak * (1.0 - DD_GUARD)

        action = {"action": "hold"}

        # --- exits first: trailing stop, decisive trend break, or brake ---
        exited = False
        if st.position > 0:
            # decisive break needs a real multi-hour down-move, not one noisy step
            decisive_break = st.bearish() and st.momentum(24) < -0.02
            if dd_brake or st.trail_hit(logc) or decisive_break:
                st.pending_sell = st.position
                st.cooldown = COOLDOWN
                action = {"action": "sell", "pct": 100}
                exited = True
        # --- entries (fresh buys, and pyramid adds while holding) ---
        if (not exited and st.pending_buy == 0.0 and step <= LAST_ENTRY_STEP
                and st.cooldown == 0
                and (MAX_ENTRIES == 0 or st.entries < MAX_ENTRIES)):
            pct = 0
            if (st.position > 0 and not st.pyramided and st.bullish()
                    and st.momentum(MOM_ENTRY_N) > PYRAMID_MIN):
                # pyramid: trend confirmed while already holding the core
                st.pyramided = True
                pct = PYRAMID_PCT
            elif st.position == 0 and st.bullish():
                pct = BUY_PCT
                if SIZE_MODE == "ranked":
                    order = sorted(ASSETS, key=lambda a: states[a].momentum(MOM_ENTRY_N),
                                   reverse=True)
                    pct = {order[0]: 40, order[1]: 30, order[2]: 20}[asset]
            elif (st.position == 0 and not st.core_done and CORE_PCT > 0
                    and step >= CORE_STEP and st.momentum(MOM_ENTRY_N) > CORE_MOM_MIN):
                # core: small early stake unless clearly downtrending; chop
                # costs little in drawdown and catches a rally from its start
                st.core_done = True
                pct = CORE_PCT
            elif (not probe_done and step >= PROBE_STEP and filled_trades == 0
                    and len(st.closes) >= WARMUP):
                # probe: only on the relatively strongest asset at this step
                best = max(ASSETS, key=lambda a: states[a].momentum(24))
                if asset == best:
                    probe_done = True
                    pct = 20
            if pct:
                # Only send what our own balance can afford: the engine
                # computes the spend from ITS total holdings, which tracks
                # our equity estimate closely, so shrink the pct (never below
                # the protocol floor of 20) instead of sending an order the
                # engine would reject outright.
                reserved = sum(s.pending_buy for s in states.values())
                affordable = int(100.0 * (btc - reserved) * 0.98 / equity) if equity > 0 else 0
                pct = max(20, min(100, int(pct)))
                if affordable < 20:
                    pct = 0
                elif affordable < pct:
                    pct = affordable
                if pct:
                    st.pending_buy = equity * pct / 100.0
                    action = {"action": "buy", "pct": pct}
        out.write(json.dumps(action, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
