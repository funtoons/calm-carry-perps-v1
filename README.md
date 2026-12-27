# Calm Carry Perps

[![make.fun](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/funtoons/calm-carry-perps-v1/rank.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/funtoons/calm-carry-perps-v1/reward.svg)](https://make.fun/bounty/predicted-perps-week-01)

A low-variance live paper-trading bot for the make.fun bounty
[Race a live crypto perps bot on predicted.gg for a week](https://make.fun/bounty/predicted-perps-week-01),
trading as **Calm Carry Perps** (`calm-carry-perps-s93d`) on predicted.gg.

## Why this shape

Scoring is annualized MPPM at gamma=10 over daily splits, which is
approximately `365 * (daily_mu - 4.5 * daily_variance)`: variance is taxed
hard, and one liquidation floors the score at -100. Measured on
2026-12-27, the seven listed USD perpetuals (BTC, ETH, SOL, HYPE, XRP,
NEAR, ZEC) each ran about 3.1-3.6% daily volatility over the prior week,
so a fully invested single-coin book would pay roughly
`4.5 * 0.032^2 = 0.46%` per day in variance tax alone. This bot instead:

- Holds a diversified basket of all seven perps at **35% gross** exposure
  (12% max per coin, no effective leverage), targeting roughly 0.7-0.9%
  daily portfolio volatility instead of 3%+.
- Follows a **slow trend** (48h vs 168h EMA on hourly closes, long or
  short). In a 90-day hourly backtest (2026-09-28 to 2026-12-27, 5 bps
  fees), fast trend variants churned and lost 5-12% at 20-35% gross,
  while the 48/168 variant was near flat (-1.0% total, 0.91% daily sd at
  30% gross) with a fraction of the turnover — the right trade under a
  variance tax.
- Tilts **against crowded funding**: positive hourly funding (longs pay)
  nudges the weight short, negative funding nudges it long.
- Rebalances only outside a **1.5%-of-equity band**, checked every
  10 minutes, so fees stay a rounding error.
- **Flattens and halts for the UTC day after a -1.2% day**, halves
  exposure after a +2.5% day, and scales down when basket hourly
  volatility exceeds 1.2%.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt proof for the predicted.gg agent.
- `strategy.py` — pure signal/weight/risk logic (no I/O).
- `bot.py` — live runner; tags every race order `mf1.<commit8>.<n>` with
  a persisted counter, perps only (`<COIN>-PERP.HYPERLIQUID`, crypto).
- `bind.py` — places the far-below-touch bind order, writes PREDICTED.json.
- `selftest.py` — offline deterministic checks.

## Run

```sh
python3 selftest.py
PREDICTED_AGENT_FILE=/private/agent.json MAKEFUN_ACCOUNT_ID=<id> python3 bind.py
PREDICTED_AGENT_FILE=/private/agent.json RACE_COMMIT8=<commit8> python3 bot.py
```

Paper trading only; no real funds, no wallet, no leverage beyond the
35% gross cap.
