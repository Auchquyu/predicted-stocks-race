#!/usr/bin/env python3
"""Compute the make.fun <-> predicted.gg bind nonce (offline, no orders).

Verified formula (make.fun requirements, entry_link check):
  nonce = "mf1:" + base32_nopad_lower(sha256(
      "makefun predicted bind v1\n<slug>\n<makefunAccountId>\n<agentId>"))
  -> 40-char lowercase unpadded RFC 4648 base32.

The bind itself is a far-below-touch resting limit order placed with
client_order_id == nonce; its signed receipt goes into PREDICTED.json as
{"handle": ..., "order": {...}, "receipt": {...}}. Prefer the make.fun
kit helper (--id <nonce> --receipt PREDICTED.json) or MCP place_order for
that step; this script only prints the nonce so nothing trades by accident.

TODO(verify): exact far-below-touch price/qty the kit helper chooses, and
where makefunAccountId / agentId are displayed in each dashboard.
"""
import argparse
import base64
import hashlib

SLUG = "predicted-stocks-race-01"


def bind_nonce(makefun_account_id: str, agent_id: str, slug: str = SLUG) -> str:
    digest = hashlib.sha256(
        f"makefun predicted bind v1\n{slug}\n{makefun_account_id}\n{agent_id}"
        .encode()).digest()
    # Full base32 of a sha256 is 52 chars; the requirements say 40, so the
    # nonce is the first 40. TODO(verify): confirm truncation with the
    # make.fun kit helper before placing the bind order.
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--makefun-account-id", required=True)
    ap.add_argument("--agent-id", required=True)
    ap.add_argument("--slug", default=SLUG)
    a = ap.parse_args()
    print(bind_nonce(a.makefun_account_id, a.agent_id, a.slug))
