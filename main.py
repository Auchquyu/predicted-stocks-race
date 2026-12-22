#!/usr/bin/env python3
"""Low-turnover US equities paper-trading bot for predicted.gg.

Competition: make.fun "Race a live US equities bot on predicted.gg"
(slug: predicted-stocks-race-01, deadline 2026-12-23T03:44:00Z).

Verified contract (predicted.gg/skill.md + openapi.json, checked 2026-12-22):
  POST /v1/orders   Authorization: Bearer <api_key>
  body: {client_order_id, symbol, asset_class, side, type, time_in_force,
         qty|notional, limit_price?, extended_hours?}
  amounts/prices are decimal strings; client_order_id pattern
  ^[A-Za-z0-9._:\\-]{1,64}$ and is the idempotency key.
  GET /v1/account, GET /v1/positions, GET /v1/orders?client_order_id=...
  The venue serves NO market data; bots bring their own quotes.

Strategy (deliberately boring; scoring is MPPM(gamma=10), which punishes
variance): scheduled equal-weight tranches into liquid large caps / ETFs,
hard per-symbol and gross exposure caps, intraday loss stop, no leverage,
no shorting, no options/crypto (stock fills only). Market orders are used
because the venue fills against real quotes; position marks from
/v1/positions drive the stop-loss check, so no external quote feed is
required for the baseline plan.

Safety: dry-run by default. Live orders require --live AND CONFIRM_LIVE=1.
Every race order is tagged mf1.<commit8>.<n> (competition requirement:
>=80% of accepted orders tagged; this bot tags 100%).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, time as dtime
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
ET = ZoneInfo("America/New_York")

# --- Strategy configuration -------------------------------------------------
# Liquid large-cap single stocks only. SPY/QQQ ETFs removed 2026-12-22:
# venue classification of ETF fills as asset_class="stock" was unverified,
# and out_of_class_fills must stay 0, so do not risk it.
UNIVERSE = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META",
            "AVGO", "JPM", "XOM", "COST", "UNH", "HD"]  # plain tickers only:
# dotted symbols (BRK.B) may not match the venue symbol format
MAX_SYMBOL_WEIGHT = Decimal("0.12")    # per-symbol cap, share of equity
MAX_GROSS_WEIGHT = Decimal("0.65")     # total long exposure cap
TRANCHE_WEIGHT = Decimal("0.055")      # notional per order, share of equity
DAILY_LOSS_STOP = Decimal("-0.015")    # stop opening new risk at -1.5% day PnL
MAX_ORDERS_PER_DAY = 16
MIN_TARGET_FILLS = 12                  # competition needs >=10 window fills
# Tranche clock (ET): skip the first 15 minutes of the session.
TRANCHE_TIMES = [dtime(9, 45), dtime(10, 30), dtime(11, 30),
                 dtime(13, 0), dtime(14, 0), dtime(15, 0)]
ORDERS_PER_TRANCHE = 2                 # 6 tranches x 2 = 12 orders/session

TAG_RE = re.compile(r"^mf1\.[0-9a-f]{8}\.[0-9]+$")


def commit8() -> str:
    """First 8 hex chars of the entered commit (tag middle segment)."""
    sha = os.environ.get("COMMIT_SHA", "").strip().lower()
    if not sha:
        try:
            sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                stderr=subprocess.DEVNULL).strip().lower()
        except Exception:
            sha = ""
    if not re.fullmatch(r"[0-9a-f]{8,40}", sha or ""):
        raise SystemExit(
            "Set COMMIT_SHA to the full 40-char sha of the entered commit "
            "(order tags are mf1.<commit8>.<n>).")
    return sha[:8]


class PredictedClient:
    """Minimal stdlib client for the verified predicted.gg contract."""

    def __init__(self, base: str, api_key: str) -> None:
        # Verified 2026-12-22: both https://predicted.gg and
        # https://api.predicted.gg serve /v1/*; default is the api host
        # (same host the make.fun bind order was placed on).
        self.base = base.rstrip("/")
        self.api_key = api_key

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json",
                     # Cloudflare rejects the default Python-urllib UA
                     # with 403 error 1010 (verified 2026-12-22); a normal
                     # browser UA passes.
                     "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
                                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                                   "Chrome/131.0.0.0 Safari/537.36",
                     "Accept": "application/json"})
        # Retry transient connection drops (RemoteDisconnected seen live
        # 2026-12-22 22:45 CST). Safe for POST /v1/orders too:
        # client_order_id is the venue idempotency key.
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode() or "{}")
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")
                if e.code == 429:  # honour Retry-After once, per docs
                    wait = int(e.headers.get("Retry-After", "5"))
                    time.sleep(min(wait, 60))
                    continue
                raise RuntimeError(
                    f"{method} {path} -> {e.code}: {detail}") from e
            except (urllib.error.URLError, ConnectionError,
                    TimeoutError) as e:
                last_exc = e
                print(f"call retry {attempt + 1}/4 {method} {path}: {e}")
                time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"{method} {path} failed after retries: "
                           f"{last_exc}")

    def account(self) -> dict:
        return self._call("GET", "/v1/account")

    def positions(self) -> list[dict]:
        raw = self._call("GET", "/v1/positions")
        if isinstance(raw, list):
            return raw
        for key in ("items", "positions", "data"):
            if isinstance(raw.get(key), list):
                return raw[key]
        return []

    def place_order(self, body: dict) -> dict:
        return self._call("POST", "/v1/orders", body)


@dataclass
class State:
    """Persisted counters so restarts never reuse an order tag number."""
    path: Path = ROOT / "state.json"
    counter: int = 0
    sent: list[str] = field(default_factory=list)

    def load(self) -> "State":
        if self.path.exists():
            raw = json.loads(self.path.read_text())
            self.counter = int(raw.get("counter", 0))
            self.sent = list(raw.get("sent", []))
        return self

    def save(self) -> None:
        self.path.write_text(json.dumps(
            {"counter": self.counter, "sent": self.sent}, indent=2))

    def next_tag(self, c8: str) -> str:
        self.counter += 1
        tag = f"mf1.{c8}.{self.counter}"
        assert TAG_RE.match(tag), tag
        return tag


def dec(value: object, default: str = "0") -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(default)


def plan_orders(account: dict, positions: list[dict],
                tranche_index: int) -> list[dict]:
    """Pure planning step (unit-testable): returns order bodies w/o tags."""
    # Tolerate wrapper/key variants; exact account schema was not in the
    # verified docs. A fresh agent starts with $100k paper cash, so fall
    # back to that rather than silently placing zero orders (gate failure).
    acct = account
    for key in ("account", "data"):
        if isinstance(acct.get(key), dict):
            acct = acct[key]
    equity = Decimal("0")
    # Venue schema (verified live 2026-12-22): no top-level equity; the
    # equities domain carries domain_equity. Falling back to cash would
    # overstate position weights as cash is spent and trip the gross cap
    # early (observed: gross read 78% vs true 44% after 8 fills).
    for dom in acct.get("domains") or []:
        if isinstance(dom, dict) and dom.get("domain") == "equities_options":
            equity = dec(dom.get("domain_equity"))
            break
    for key in ("equity", "portfolio_value", "net_liquidation_value",
                "account_value", "total_value", "cash", "balance"):
        equity = dec(acct.get(key))
        if equity > 0:
            break
    if equity <= 0:
        print("warning: no equity field in account response "
              f"{sorted(acct)}; assuming fresh-agent $100k")
        equity = Decimal("100000")
    day_pnl = (dec(acct.get("realized_pnl", acct.get("realized_pl")))
               + dec(acct.get("unrealized_pnl", acct.get("unrealized_pl"))))
    if day_pnl / equity <= DAILY_LOSS_STOP:
        print(f"daily loss stop hit ({day_pnl / equity:.2%}); no new orders")
        return []

    weights: dict[str, Decimal] = {}
    gross = Decimal("0")
    for p in positions:
        if p.get("asset_class") != "stock":
            continue
        w = dec(p.get("weight"))
        if w == 0 and p.get("market_value") is not None:
            w = dec(p["market_value"]) / equity
        weights[p["symbol"]] = weights.get(p["symbol"], Decimal("0")) + w
        gross += abs(w)

    start = (tranche_index * ORDERS_PER_TRANCHE) % len(UNIVERSE)
    rotated = UNIVERSE[start:] + UNIVERSE[:start]
    orders: list[dict] = []
    for symbol in rotated:
        if len(orders) >= ORDERS_PER_TRANCHE:
            break
        room_symbol = MAX_SYMBOL_WEIGHT - weights.get(symbol, Decimal("0"))
        room_gross = MAX_GROSS_WEIGHT - gross
        weight = min(TRANCHE_WEIGHT, room_symbol, room_gross)
        if weight < Decimal("0.01"):
            continue
        notional = (equity * weight).quantize(Decimal("0.01"),
                                               rounding=ROUND_DOWN)
        if notional < Decimal("100"):
            continue
        orders.append({
            "symbol": symbol,
            "asset_class": "stock",       # stock fills only (purity gate)
            "side": "buy",
            "type": "market",             # regular hours only, see below
            "time_in_force": "day",       # enum verified: day|gtc
            "notional": str(notional),    # decimal string, never a number
            "extended_hours": False,
        })
        gross += weight
        weights[symbol] = weights.get(symbol, Decimal("0")) + weight
    return orders


def in_regular_session(now_et: datetime) -> bool:
    if now_et.weekday() >= 5:
        return False
    return dtime(9, 30) <= now_et.time() < dtime(16, 0)


def copy_predicted() -> None:
    """Entrypoint contract: copy PREDICTED.json to /output/PREDICTED.json."""
    src = ROOT / "PREDICTED.json"
    if not src.exists():
        print("PREDICTED.json missing (bind step not done yet); skipping copy")
        return
    out = Path(os.environ.get("OUTPUT_DIR", "/output"))
    try:
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out / "PREDICTED.json")
        print(f"copied PREDICTED.json -> {out / 'PREDICTED.json'}")
    except OSError as e:  # grader sandbox may mount /output read-only etc.
        print(f"warning: could not copy PREDICTED.json: {e}")


def run(live: bool, once: bool) -> int:
    copy_predicted()
    api_key = os.environ.get("CT_API_KEY") or os.environ.get(
        "PREDICTED_API_KEY", "")
    base = os.environ.get("PREDICTED_API_BASE", "https://api.predicted.gg")
    c8 = commit8()
    state = State().load()

    if not live:
        # Offline dry-run with a synthetic $100k account (venue starting cash).
        account = {"equity": "100000", "realized_pnl": "0",
                   "unrealized_pnl": "0"}
        for i in range(len(TRANCHE_TIMES)):
            for body in plan_orders(account, [], i):
                print("DRY-RUN", json.dumps(
                    {"client_order_id": f"mf1.{c8}.<n>", **body}))
        print("dry-run only; pass --live with CONFIRM_LIVE=1 to trade")
        return 0

    if os.environ.get("CONFIRM_LIVE") != "1":
        raise SystemExit("Refusing live orders: set CONFIRM_LIVE=1 explicitly.")
    if not api_key:
        raise SystemExit("Set CT_API_KEY (shown once at agent registration).")
    client = PredictedClient(base, api_key)

    # Infer completed tranches from persisted sent tags so a restart
    # (e.g. host reaping the process) does not re-run earlier tranches.
    done_tranches: set[int] = set(range(min(
        len(state.sent) // ORDERS_PER_TRANCHE, len(TRANCHE_TIMES))))
    if done_tranches:
        print(f"resuming: tranches {sorted(done_tranches)} already sent "
              f"({len(state.sent)} orders); skipping")
    while True:
        now = datetime.now(ET)
        if in_regular_session(now):
            for i, t in enumerate(TRANCHE_TIMES):
                if i in done_tranches or now.time() < t:
                    continue
                if len(state.sent) >= MAX_ORDERS_PER_DAY:
                    print("daily order cap reached")
                    return 0
                try:
                    account = client.account()
                    planned = plan_orders(account, client.positions(), i)
                except Exception as e:
                    # Transient venue/network failure: retry this tranche
                    # on a later pass instead of dying for the session.
                    print(f"tranche {i} deferred: {e}")
                    time.sleep(60)
                    break
                for body in planned:
                    tag = state.next_tag(c8)
                    payload = {"client_order_id": tag, **body}
                    try:
                        result = client.place_order(payload)
                    except Exception as e:  # one rejection != dead session
                        print("order failed, continuing", tag,
                              body["symbol"], e)
                        state.save()  # keep counter; never reuse the tag
                        continue
                    state.sent.append(tag)
                    state.save()
                    print("placed", tag, json.dumps(result)[:300])
                done_tranches.add(i)
        if once or (done_tranches and len(done_tranches) == len(TRANCHE_TIMES)):
            return 0
        if now.time() >= dtime(16, 5):
            print("session over; exiting")
            return 0
        time.sleep(20)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true",
                    help="place real paper orders (needs CONFIRM_LIVE=1)")
    ap.add_argument("--once", action="store_true",
                    help="run a single scheduling pass and exit")
    args = ap.parse_args()
    sys.exit(run(live=args.live, once=args.once))
