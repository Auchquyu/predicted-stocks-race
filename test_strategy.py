#!/usr/bin/env python3
"""Offline unit checks: python3 -m unittest test_strategy -v"""
import unittest
from decimal import Decimal

import bind
import main


class TagTests(unittest.TestCase):
    def test_tag_format(self):
        self.assertRegex("mf1.0123abcd.1", main.TAG_RE)
        self.assertNotRegex("mf1.0123abcd", main.TAG_RE)
        self.assertNotRegex("mf1:0123abcd.1", main.TAG_RE)

    def test_bind_nonce_format(self):
        nonce = bind.bind_nonce("acct-1", "agent-1")
        self.assertTrue(nonce.startswith("mf1:"))
        body = nonce[4:]
        self.assertEqual(len(body), 40)
        self.assertRegex(body, r"^[a-z2-7]{40}$")


class PlanTests(unittest.TestCase):
    ACCOUNT = {"equity": "100000", "realized_pnl": "0",
               "unrealized_pnl": "0"}

    def test_tranche_orders_stock_only_and_capped(self):
        orders = main.plan_orders(self.ACCOUNT, [], 0)
        self.assertEqual(len(orders), main.ORDERS_PER_TRANCHE)
        for o in orders:
            self.assertEqual(o["asset_class"], "stock")
            self.assertEqual(o["type"], "market")
            self.assertIsInstance(o["notional"], str)
            self.assertLessEqual(Decimal(o["notional"]),
                                 Decimal("100000") * main.MAX_SYMBOL_WEIGHT)

    def test_full_session_reaches_fill_target(self):
        total = sum(len(main.plan_orders(self.ACCOUNT, [], i))
                    for i in range(len(main.TRANCHE_TIMES)))
        self.assertGreaterEqual(total, main.MIN_TARGET_FILLS)

    def test_loss_stop_blocks_orders(self):
        account = {"equity": "98000", "realized_pnl": "-2000",
                   "unrealized_pnl": "0"}
        self.assertEqual(main.plan_orders(account, [], 0), [])

    def test_symbol_cap_respected(self):
        positions = [{"symbol": "SPY", "asset_class": "stock",
                      "weight": "0.12", "market_value": "12000"}]
        orders = main.plan_orders(self.ACCOUNT, positions, 0)
        self.assertNotIn("SPY", [o["symbol"] for o in orders])


if __name__ == "__main__":
    unittest.main()
