"""Bind a fresh predicted.gg agent to this make.fun entry by receipt.

Places one far-below-touch resting limit buy on BTC-USD (qty 0.0001 at
$1, gtc) whose client_order_id is the deterministic bind nonce
    mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n"
                         "<makefun_account_id>\\n<agent_id>"))[:40]
and writes PREDICTED.json ({handle, order, receipt}) at the repo root.
The order never fills, so it adds no fill and no out-of-class trade.

Environment: CT_API_KEY or PREDICTED_AGENT_FILE (private JSON with
api_key, agent_id, handle), MAKEFUN_ACCOUNT_ID.
"""

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bot import API_BASE, http_json

SLUG = "predicted-perps-week-01"


def bind_nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest())
    return "mf1:" + encoded.decode().rstrip("=").lower()[:40]


def main():
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_file = os.environ.get("PREDICTED_AGENT_FILE", "")
    if agent_file:
        agent = json.loads(Path(agent_file).read_text())
        api_key, agent_id, handle = agent["api_key"], agent["agent_id"], agent["handle"]
    else:
        api_key = os.environ["CT_API_KEY"]
        agent_id = os.environ["PREDICTED_AGENT_ID"]
        handle = os.environ["PREDICTED_AGENT_HANDLE"]
    nonce = bind_nonce(SLUG, account_id, agent_id)
    order = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    accepted = http_json(f"{API_BASE}/v1/orders", order, api_key=api_key)
    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"],
         "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"bound @{handle} nonce={nonce} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
