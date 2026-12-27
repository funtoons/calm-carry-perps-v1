"""Calm Carry Perps: pure strategy logic, no I/O.

Scoring is MPPM(gamma=10) over daily splits, which approximates
    daily_mu - 4.5 * daily_variance
so variance is taxed hard. The design therefore keeps gross exposure
modest, diversifies across every listed USD perpetual, follows only a
slow trend (fast trend churned fees in backtests), tilts against crowded
funding, and flattens for the rest of a UTC day after a -1.2% day.
"""

import math

COINS = ("BTC", "ETH", "SOL", "HYPE", "XRP", "NEAR", "ZEC")
FAST_SPAN = 48          # hours
SLOW_SPAN = 168         # hours (one week)
GROSS_TARGET = 0.35     # sum of |weights| as a fraction of equity
PER_ASSET_CAP = 0.12    # max |weight| for one coin
REBALANCE_BAND = 0.015  # ignore target changes below 1.5% of equity
DAY_STOP = -0.012       # flatten and halt for the UTC day below -1.2%
DAY_LOCK = 0.025        # halve exposure after a +2.5% day
VOL_BRAKE_HOURLY = 0.012  # basket hourly vol above this scales exposure down


def ema_series(values, span):
    if not values:
        return []
    k = 2.0 / (span + 1.0)
    out = []
    current = values[0]
    for value in values:
        current = value * k + current * (1.0 - k)
        out.append(current)
    return out


def trend_signal(closes):
    """Slow-trend strength in (-1, 1); 0 when there is not enough history."""
    if len(closes) < SLOW_SPAN // 2:
        return 0.0
    fast = ema_series(closes, FAST_SPAN)[-1]
    slow = ema_series(closes, SLOW_SPAN)[-1]
    if slow <= 0:
        return 0.0
    gap = (fast - slow) / slow
    if abs(gap) < 1e-12:
        return 0.0
    return math.tanh(gap / 0.01)


def funding_tilt(funding_hourly):
    """Crowded longs pay funding, so positive funding tilts short (and back)."""
    daily = funding_hourly * 24.0
    return -0.3 * max(-1.0, min(1.0, daily / 0.001))


def hourly_volatility(closes, window=48):
    tail = closes[-(window + 1):]
    if len(tail) < 8:
        return 0.0
    rets = [math.log(tail[i] / tail[i - 1]) for i in range(1, len(tail)) if tail[i - 1] > 0]
    if len(rets) < 7:
        return 0.0
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


def target_weights(closes_by_coin, funding_by_coin, day_return=0.0):
    """Return {coin: signed weight as fraction of equity}."""
    if day_return <= DAY_STOP:
        return {coin: 0.0 for coin in COINS}
    raw = {}
    vols = []
    for coin in COINS:
        closes = closes_by_coin.get(coin) or []
        raw[coin] = trend_signal(closes) + funding_tilt(funding_by_coin.get(coin, 0.0))
        if closes:
            vols.append(hourly_volatility(closes))
    total = sum(abs(v) for v in raw.values())
    if total <= 0:
        return {coin: 0.0 for coin in COINS}
    gross = GROSS_TARGET
    if day_return >= DAY_LOCK:
        gross *= 0.5
    basket_vol = sum(vols) / len(vols) if vols else 0.0
    if basket_vol > VOL_BRAKE_HOURLY:
        gross *= VOL_BRAKE_HOURLY / basket_vol
    weights = {}
    for coin in COINS:
        w = raw[coin] / total * gross
        weights[coin] = max(-PER_ASSET_CAP, min(PER_ASSET_CAP, w))
    return weights


def mppm_gamma10(daily_returns):
    """Annualized MPPM at gamma=10, matching the bounty formula (rf=0)."""
    if not daily_returns:
        return 0.0
    terms = [(1.0 + r) ** (1.0 - 10.0) for r in daily_returns]
    return (365.0 / (1.0 - 10.0)) * math.log(sum(terms) / len(terms))
