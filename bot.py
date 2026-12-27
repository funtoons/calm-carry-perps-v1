"""Live runner for Calm Carry Perps on predicted.gg paper perpetuals.

Environment:
  CT_API_KEY            predicted.gg agent key (or PREDICTED_AGENT_FILE
                        pointing at a private JSON file holding "api_key")
  RACE_COMMIT8          first 8 hex chars of the submitted commit
  BOT_STATE_FILE        JSON state path (counter, day anchor); default
                        ./bot-state.json next to this file
  POLL_INTERVAL_SEC     seconds between checks (default 600)
  DRY_RUN=1             print intended orders, send nothing

Every race order is a market order on <COIN>-PERP.HYPERLIQUID with
asset_class "crypto" and client_order_id mf1.<commit8>.<n>, where n is a
persisted monotonically increasing counter, so a restart never reuses an
id (predicted.gg treats client_order_id as the idempotency key).
Prices and funding come from Hyperliquid's public info API; predicted.gg
itself serves no quotes. HTTP goes through curl because the venue's
chunked responses break Python's urllib reader; the API key is passed in
a curl config on stdin, never in argv.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
HL_INFO = "https://api.hyperliquid.xyz/info"
USER_AGENT = "calm-carry-perps"


def log(message):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def http_json(url, payload=None, api_key=None):
    """One JSON request via curl; returns the parsed body or raises."""
    config_lines = [f'user-agent = "{USER_AGENT}"', 'header = "Accept: application/json"']
    if api_key:
        config_lines.append(f'header = "Authorization: Bearer {api_key}"')
    payload_path = None
    cmd = ["curl", "-sS", "--max-time", "30", "-K", "-", "-w", "\n%{http_code}"]
    if payload is not None:
        config_lines.append('header = "Content-Type: application/json"')
        fd, payload_path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(payload))
        cmd += ["-X", "POST", "--data-binary", f"@{payload_path}"]
    cmd.append(url)
    try:
        proc = subprocess.run(cmd, input="\n".join(config_lines), capture_output=True,
                              text=True, timeout=40)
    finally:
        if payload_path:
            os.unlink(payload_path)
    if proc.returncode != 0:
        raise RuntimeError(f"curl {url} failed: {proc.stderr.strip()[:200]}")
    body, _, code = proc.stdout.rpartition("\n")
    if not code.startswith("2"):
        raise RuntimeError(f"HTTP {code} {url}: {body[:300]}")
    return json.loads(body)


def load_api_key():
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_AGENT_FILE", "").strip()
    if path:
        return json.loads(Path(path).read_text())["api_key"]
    raise RuntimeError("set CT_API_KEY or PREDICTED_AGENT_FILE")


class State:
    def __init__(self, path):
        self.path = Path(path)
        self.data = {"counter": 0, "day": "", "day_start_equity": 0.0, "orders": []}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text()))

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        os.replace(tmp, self.path)

    def next_id(self, commit8):
        self.data["counter"] += 1
        self.save()
        return f"mf1.{commit8}.{self.data['counter']}"


def fetch_market():
    """Hourly closes (10 days) and hourly funding per coin from Hyperliquid."""
    now_ms = int(time.time() * 1000)
    closes, funding = {}, {}
    meta = http_json(HL_INFO, {"type": "metaAndAssetCtxs"})
    universe = [u["name"] for u in meta[0]["universe"]]
    for coin in strategy.COINS:
        candles = http_json(HL_INFO, {"type": "candleSnapshot", "req": {
            "coin": coin, "interval": "1h",
            "startTime": now_ms - 10 * 86400 * 1000, "endTime": now_ms}})
        closes[coin] = [float(c["c"]) for c in candles]
        ctx = meta[1][universe.index(coin)]
        funding[coin] = float(ctx.get("funding") or 0.0)
    return closes, funding


def fetch_increments(api_key):
    """Per-symbol quantity step; orders off-step are refused (422)."""
    doc = http_json(f"{API_BASE}/v1/instruments?asset_class=crypto"
                    "&instrument_type=perp&limit=100", api_key=api_key)
    return {i["symbol"]: float(i["qty_increment"]) for i in doc.get("items", [])}


def floor_to_step(qty, step):
    import math
    units = math.floor(qty / step + 1e-9)
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return f"{units * step:.{decimals}f}"


def run_cycle(api_key, commit8, state, dry_run):
    increments = fetch_increments(api_key)
    account = http_json(f"{API_BASE}/v1/account", api_key=api_key)
    equity = float(account["equity"])
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state.data["day"] != today:
        state.data["day"] = today
        state.data["day_start_equity"] = equity
        state.save()
    day_return = equity / state.data["day_start_equity"] - 1.0 \
        if state.data["day_start_equity"] > 0 else 0.0

    positions = {}
    for item in http_json(f"{API_BASE}/v1/positions", api_key=api_key).get("items", []):
        positions[item["symbol"]] = item

    closes, funding = fetch_market()
    weights = strategy.target_weights(closes, funding, day_return)
    log(f"equity={equity:.2f} day_return={day_return:+.4%} "
        f"weights=" + " ".join(f"{c}:{weights[c]:+.3f}" for c in strategy.COINS))

    # The race needs >=10 fills; guarantee at least one genuine rebalance
    # fill per UTC day by allowing the largest sub-band delta through once.
    traded_today = any(o.get("at", "").startswith(today) for o in state.data["orders"])
    deltas = {}
    for coin in strategy.COINS:
        held_qty = float(positions.get(f"{coin}-PERP.HYPERLIQUID", {}).get("qty") or 0.0)
        deltas[coin] = weights[coin] * equity - held_qty * closes[coin][-1]
    daily_coin = max(deltas, key=lambda c: abs(deltas[c])) if not traded_today else None

    for coin in strategy.COINS:
        symbol = f"{coin}-PERP.HYPERLIQUID"
        price = closes[coin][-1]
        held = positions.get(symbol, {})
        target_value = weights[coin] * equity
        delta = deltas[coin]
        if abs(delta) < strategy.REBALANCE_BAND * equity:
            if not (coin == daily_coin and abs(delta) > 0.003 * equity):
                continue
        # One order may open/add at most 25% of equity; our caps stay below.
        side = "buy" if delta > 0 else "sell"
        qty = abs(delta) / price
        step = increments.get(symbol)
        qty_text = floor_to_step(qty, step) if step else f"{qty:.6f}"
        if float(qty_text) <= 0:
            continue
        if target_value == 0.0 and held.get("qty"):
            # Flatten exactly: reuse the venue's own quantity string so no
            # rounding dust position survives the day stop.
            qty_text = str(abs(float(held["qty"])))
        order = {
            "client_order_id": state.next_id(commit8),
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": qty_text,
            "time_in_force": "gtc",
        }
        if dry_run:
            log(f"DRY {side} {order['qty']} {symbol} id={order['client_order_id']}")
            continue
        try:
            accepted = http_json(f"{API_BASE}/v1/orders", order, api_key=api_key)
        except Exception as exc:
            log(f"{symbol} order refused: {exc}")
            continue
        receipt = accepted.get("receipt", {})
        record = {"id": order["client_order_id"], "symbol": symbol, "side": side,
                  "qty": order["qty"], "order_id": receipt.get("order_id"),
                  "status": accepted.get("order", {}).get("status"),
                  "at": datetime.now(timezone.utc).isoformat()}
        state.data["orders"].append(record)
        state.save()
        log(f"{side} {order['qty']} {symbol} id={order['client_order_id']} "
            f"status={record['status']} order={record['order_id']}")


def main():
    api_key = load_api_key()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if len(commit8) != 8 or any(c not in "0123456789abcdef" for c in commit8):
        raise RuntimeError("RACE_COMMIT8 must be 8 hex chars of the submitted commit")
    state = State(os.environ.get(
        "BOT_STATE_FILE", str(Path(__file__).with_name("bot-state.json"))))
    poll = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "600")))
    dry_run = os.environ.get("DRY_RUN") == "1"
    log(f"starting commit8={commit8} poll={poll}s dry_run={dry_run} "
        f"counter={state.data['counter']}")
    while True:
        try:
            run_cycle(api_key, commit8, state, dry_run)
        except Exception as exc:  # keep the week-long race alive through blips
            log(f"cycle failed: {exc}")
        if os.environ.get("RUN_ONCE") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    sys.exit(main())
