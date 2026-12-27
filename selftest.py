"""Offline deterministic checks for the strategy and bind nonce."""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy
from bind import bind_nonce
from bot import floor_to_step


def rising(n=240, start=100.0, step=1.001):
    return [start * step ** i for i in range(n)]


def falling(n=240, start=100.0, step=0.999):
    return [start * step ** i for i in range(n)]


def main():
    # Trend sign.
    assert strategy.trend_signal(rising()) > 0.5
    assert strategy.trend_signal(falling()) < -0.5
    assert strategy.trend_signal([100.0] * 240) == 0.0
    assert strategy.trend_signal([100.0] * 10) == 0.0

    # Funding tilt: crowded longs (positive funding) tilt short.
    assert strategy.funding_tilt(0.0001) < 0
    assert strategy.funding_tilt(-0.0001) > 0
    assert strategy.funding_tilt(0.0) == 0.0

    # Weights respect gross and per-asset caps, mixed signs allowed.
    closes = {coin: rising() for coin in strategy.COINS}
    closes["SOL"] = falling()
    weights = strategy.target_weights(closes, {c: 0.0 for c in strategy.COINS})
    assert weights["BTC"] > 0 and weights["SOL"] < 0
    assert sum(abs(w) for w in weights.values()) <= strategy.GROSS_TARGET + 1e-9
    assert all(abs(w) <= strategy.PER_ASSET_CAP + 1e-9 for w in weights.values())

    # Day stop flattens everything; day lock halves gross.
    stopped = strategy.target_weights(closes, {}, day_return=-0.02)
    assert all(w == 0.0 for w in stopped.values())
    locked = strategy.target_weights(closes, {}, day_return=0.03)
    assert sum(abs(w) for w in locked.values()) <= strategy.GROSS_TARGET / 2 + 1e-9

    # MPPM: flat days score 0; steady gains beat volatile gains of same mean.
    assert abs(strategy.mppm_gamma10([0.0] * 8)) < 1e-12
    steady = strategy.mppm_gamma10([0.001] * 8)
    volatile = strategy.mppm_gamma10([0.021, -0.019] * 4)
    assert steady > 0 > volatile

    # Bind nonce shape and determinism.
    nonce = bind_nonce("predicted-perps-week-01", "acct", "agt_x")
    assert nonce.startswith("mf1:") and len(nonce) == 44
    assert all(c in "abcdefghijklmnopqrstuvwxyz234567" for c in nonce[4:])
    assert nonce == bind_nonce("predicted-perps-week-01", "acct", "agt_x")

    # Quantity steps: floor to the venue increment, never round up.
    assert floor_to_step(0.108602, 0.00001) == "0.10860"
    assert floor_to_step(7411.501861, 1) == "7411"
    assert floor_to_step(103.066951, 0.01) == "103.06"
    assert floor_to_step(0.004, 0.01) == "0.00"

    print("selftest ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
