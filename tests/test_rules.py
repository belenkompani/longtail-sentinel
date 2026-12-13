"""Offline tests — no network, no API keys.

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.agent import NOT_LONG_TAIL, Sentinel  # noqa: E402
from sentinel.cg import Source  # noqa: E402
from sentinel.report import _human, _short, to_html, to_markdown  # noqa: E402
from sentinel.solana import SolanaError  # noqa: E402

COIN = {
    "id": "pump-fun",
    "name": "Pump.fun",
    "symbol": "PUMP",
    "market_cap_rank": 71,
    "platforms": {"solana": "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn"},
    "market_data": {
        "current_price": {"usd": 0.00237171},
        "market_cap": {"usd": 828_686_705},
        "total_volume": {"usd": 35_441_964},
        "ath_change_percentage": {"usd": -73.10704},
    },
}

ROW = {
    "id": "pump-fun",
    "symbol": "pump",
    "name": "Pump.fun",
    "market_cap_rank": 71,
    "total_volume": 35_441_964,
    "price_change_percentage_24h_in_currency": 1.27407,
    "price_change_percentage_7d_in_currency": 8.0023,
    "price_change_percentage_30d_in_currency": -31.7414,
}


class StubCG:
    def coin(self, coin_id):
        return COIN, Source(f"CoinGecko /coins/{coin_id}", "https://example/coin")


class StubRPC:
    def __init__(self, mint):
        self._mint = mint

    def mint_info(self, address):
        if isinstance(self._mint, Exception):
            raise self._mint
        return dict(self._mint, address=address), "https://rpc.test"


def sentinel_with(mint_authority, freeze_authority, liquidity=None):
    rpc = StubRPC({
        "decimals": 6,
        "supply_raw": "81728623667957",
        "mint_authority": mint_authority,
        "freeze_authority": freeze_authority,
        "program": "spl-token",
        "space": 82,
        "rent_lamports": 1,
        "is_initialized": True,
    })
    return Sentinel(StubCG(), rpc, min_volume_usd=liquidity or 250_000)


class TestRules(unittest.TestCase):
    def test_revoked_authorities_and_healthy_liquidity_is_clean(self):
        finding = sentinel_with(None, None).verify(ROW)
        self.assertEqual(finding.verdict, "CLEAN")
        self.assertEqual(finding.flags, [])
        self.assertEqual(finding.onchain["supply"], 81_728_623.667957)

    def test_live_mint_authority_is_a_risk(self):
        finding = sentinel_with("8n2uiRUd", None).verify(ROW)
        self.assertEqual(finding.verdict, "RISK")
        self.assertIn("mint_authority_live", [f["code"] for f in finding.flags])

    def test_live_freeze_authority_is_a_risk(self):
        finding = sentinel_with(None, "51QVCuHf").verify(ROW)
        self.assertIn("freeze_authority_live", [f["code"] for f in finding.flags])

    def test_thin_liquidity_is_a_risk(self):
        row = dict(ROW)
        stub = Sentinel(StubCG(), StubRPC({
            "decimals": 6, "supply_raw": "1", "mint_authority": None,
            "freeze_authority": None, "program": "spl-token", "space": 82,
            "rent_lamports": 1, "is_initialized": True,
        }))
        # Force a thin-liquidity case by shrinking volume in the coin payload.
        thin = dict(COIN, market_data=dict(COIN["market_data"], total_volume={"usd": 100_000}))
        original = StubCG.coin

        def coin(self, coin_id):
            return thin, Source("x", "https://example")

        StubCG.coin = coin
        try:
            finding = stub.verify(row)
        finally:
            StubCG.coin = original
        self.assertIn("thin_liquidity", [f["code"] for f in finding.flags])

    def test_rpc_failure_never_invents_onchain_state(self):
        sent = Sentinel(StubCG(), StubRPC(SolanaError("all endpoints down")))
        finding = sent.verify(ROW)
        self.assertEqual(finding.verdict, "UNVERIFIED")
        self.assertIsNone(finding.onchain)
        self.assertIn("rpc_unavailable", [f["code"] for f in finding.flags])

    def test_multichain_asset_is_not_solana_native(self):
        multi = dict(COIN, platforms={"ethereum": "0x1", "solana": "pump1", "base": "0x2"})
        StubCG.coin = lambda self, cid: (multi, Source("x", "u"))
        finding = sentinel_with(None, None).verify(ROW)
        self.assertEqual(len(finding.platforms), 3)

    def test_stables_and_wrappers_are_excluded_from_the_tail(self):
        for symbol in ("usdt", "usdc", "sol", "wbtc"):
            self.assertIn(symbol, NOT_LONG_TAIL)


class TestRendering(unittest.TestCase):
    REPORT = {
        "generated_at": "2026-12-13T02:14:13+00:00",
        "duration_s": 218.4,
        "rpc_slot": 480837144,
        "market_context": {
            "total_mcap_usd": 1_766_320_610_809.6575,
            "mcap_change_24h": -2.2109,
            "active_cryptocurrencies": 20884,
            "source": {"label": "CoinGecko /global", "url": "https://example/global"},
        },
        "screen": {
            "category": "solana-ecosystem",
            "min_volume_usd": 250_000,
            "rank_window": [15, 500],
            "candidates": 15,
            "excluded_non_native": 11,
            "sources": [],
        },
        "findings": [sentinel_with(None, None).verify(ROW).as_dict()],
        "trending": [],
    }

    def test_human_numbers(self):
        self.assertEqual(_human(1_766_320_610_809.6575), "1.77T")
        self.assertEqual(_human(20884), "20,884")
        self.assertEqual(_human(None), "—")

    def test_supply_is_human_readable_on_the_board(self):
        # A token supply of 81.7 billion used to render as 8.173e+10 on the cards.
        finding = sentinel_with(None, None).verify(ROW).as_dict()
        finding["onchain"]["supply"] = 81_728_623_667.957
        html = to_html(dict(self.REPORT, findings=[finding]))
        self.assertIn("81.73B", html)
        self.assertNotIn("e+10", html)
        self.assertNotIn("e+11", html)

    def test_source_labels_stay_short(self):
        self.assertEqual(_short("CoinGecko /coins/pump-fun?localization=false&tickers=false"),
                         "CoinGecko /coins/pump-fun")

    def test_markdown_carries_the_source_link(self):
        md = to_markdown(self.REPORT)
        self.assertIn("https://example/coin", md)
        self.assertIn("Data provided by [CoinGecko API]", md)

    def test_html_is_self_contained_and_attributed(self):
        html = to_html(self.REPORT)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("CoinGecko API", html)
        self.assertIn("solscan.io/token/pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn", html)
        self.assertNotIn(" · a · h · r · e · f", html)  # the old join-per-character bug


if __name__ == "__main__":
    unittest.main()
