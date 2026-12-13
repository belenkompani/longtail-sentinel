"""Long Tail Sentinel — an agent that screens the Solana long tail and
verifies every claim onchain before it writes the brief.

Loop: screen (CoinGecko markets) -> verify (Solana RPC mint state) ->
explain (grounded memo, every figure carries the URL it came from).

No numbers are invented: each metric stores the source URL that produced it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from .cg import CoinGecko, Source
from .solana import SolanaError, SolanaRPC

# Majors and wrappers are not "long tail"; they are skipped during screening.
NOT_LONG_TAIL = {
    "usdt", "usdc", "usds", "usd1", "dai", "fdusd", "usdtb",
    "sol", "wbtc", "weth", "weeth", "jito", "bnsol", "jupsol", "inf-sol",
    "tusd", "eurc", "pyusd", "susds", "lbtc", "cbbtc", "zbtc", "xaut", "paxg",
}


@dataclass
class Finding:
    coin_id: str
    symbol: str
    name: str
    rank: int | None
    price_usd: float | None
    market_cap: float | None
    volume_24h: float | None
    liquidity_ratio: float | None
    change_24h: float | None
    change_7d: float | None
    change_30d: float | None
    ath_change: float | None
    mint_address: str | None
    platforms: list[str] = field(default_factory=list)
    onchain: dict | None = None
    flags: list[dict] = field(default_factory=list)
    verdict: str = "UNKNOWN"
    sources: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return self.__dict__ | {"flags": self.flags, "sources": self.sources}


class Sentinel:
    def __init__(self, cg: CoinGecko, rpc: SolanaRPC, *, min_volume_usd: float = 250_000,
                 min_rank: int = 15, max_rank: int = 500):
        self.cg = cg
        self.rpc = rpc
        self.min_volume_usd = min_volume_usd
        self.min_rank = min_rank
        self.max_rank = max_rank

    # ------------------------------------------------------------------ 1
    def screen(self, want: int) -> tuple[list[dict], list[Source]]:
        # Overfetch: many high-rank Solana-ecosystem rows are wrapped or multichain
        # assets, and only Solana-native mints make it into the brief.
        limit = min(max(want * 3, want + 4), 15)
        rows, source = self.cg.markets(per_page=100, order="market_cap_desc")
        sources = [source]
        candidates = []
        for row in rows:
            symbol = (row.get("symbol") or "").lower()
            rank = row.get("market_cap_rank")
            volume = row.get("total_volume") or 0
            if symbol in NOT_LONG_TAIL:
                continue
            if rank is None or not (self.min_rank <= rank <= self.max_rank):
                continue
            if volume < self.min_volume_usd:
                continue
            candidates.append(row)
            if len(candidates) >= limit:
                break
        if not candidates:  # category returned only majors today
            return [], sources
        # Second page widens the tail when the first page is all majors.
        if len(candidates) < limit:
            more, extra = self.cg.markets(per_page=100, page=2)
            sources.append(extra)
            seen = {c["id"] for c in candidates}
            for row in more:
                symbol = (row.get("symbol") or "").lower()
                rank = row.get("market_cap_rank")
                if symbol in NOT_LONG_TAIL or row["id"] in seen:
                    continue
                if rank is None or not (self.min_rank <= rank <= self.max_rank):
                    continue
                if (row.get("total_volume") or 0) < self.min_volume_usd:
                    continue
                candidates.append(row)
                if len(candidates) >= limit:
                    break
        return candidates, sources

    # ------------------------------------------------------------------ 2
    def verify(self, row: dict) -> Finding:
        detail, coin_source = self.cg.coin(row["id"])
        market = detail.get("market_data") or {}
        price = (market.get("current_price") or {}).get("usd")
        mcap = (market.get("market_cap") or {}).get("usd")
        volume = (market.get("total_volume") or {}).get("usd")
        ath_change = (market.get("ath_change_percentage") or {}).get("usd")
        liquidity_ratio = (volume / mcap) if volume and mcap else None

        finding = Finding(
            coin_id=row["id"],
            symbol=(detail.get("symbol") or row.get("symbol") or "").lower(),
            name=detail.get("name") or row.get("name"),
            rank=detail.get("market_cap_rank"),
            price_usd=price,
            market_cap=mcap,
            volume_24h=volume,
            liquidity_ratio=liquidity_ratio,
            change_24h=row.get("price_change_percentage_24h_in_currency"),
            change_7d=row.get("price_change_percentage_7d_in_currency"),
            change_30d=row.get("price_change_percentage_30d_in_currency"),
            ath_change=ath_change,
            platforms=list((detail.get("platforms") or {}).keys()),
            mint_address=(detail.get("platforms") or {}).get("solana"),
            onchain=None,
            sources=[coin_source.as_dict()],
        )
        if not finding.mint_address:
            finding.flags.append({
                "code": "no_solana_mint",
                "severity": "info",
                "detail": "CoinGecko lists no Solana contract for this asset.",
            })
            finding.verdict = "SKIP"
            return finding

        try:
            mint, endpoint = self.rpc.mint_info(finding.mint_address)
        except SolanaError as exc:
            finding.flags.append({
                "code": "rpc_unavailable",
                "severity": "warn",
                "detail": f"Onchain check failed: {exc}",
            })
            finding.verdict = "UNVERIFIED"
            return finding

        supply_raw = mint.get("supply_raw")
        decimals = mint.get("decimals")
        supply = (
            int(supply_raw) / (10 ** decimals)
            if supply_raw is not None and decimals is not None
            else None
        )
        finding.onchain = {
            "rpc": endpoint,
            "mint": mint["address"],
            "decimals": decimals,
            "supply": supply,
            "mint_authority": mint["mint_authority"],
            "freeze_authority": mint["freeze_authority"],
            "explorer": f"https://solscan.io/token/{mint['address']}",
        }
        finding.sources.append({
            "label": f"Solana RPC getAccountInfo via {endpoint}",
            "url": f"https://solscan.io/token/{mint['address']}",
        })

        if mint["mint_authority"]:
            finding.flags.append({
                "code": "mint_authority_live",
                "severity": "risk",
                "detail": f"Mint authority {mint['mint_authority']} can still print supply.",
            })
        if mint["freeze_authority"]:
            finding.flags.append({
                "code": "freeze_authority_live",
                "severity": "risk",
                "detail": f"Freeze authority {mint['freeze_authority']} can freeze holder accounts.",
            })
        if liquidity_ratio is not None and liquidity_ratio < 0.02:
            finding.flags.append({
                "code": "thin_liquidity",
                "severity": "risk",
                "detail": f"24h volume is {liquidity_ratio:.3f} of market cap (< 0.02).",
            })
        if ath_change is not None and ath_change > -10:
            finding.flags.append({
                "code": "near_ath",
                "severity": "info",
                "detail": f"Price is within {abs(ath_change):.1f}% of its all-time high.",
            })
        if finding.change_24h is not None and abs(finding.change_24h) >= 25:
            finding.flags.append({
                "code": "violent_move",
                "severity": "warn",
                "detail": f"24h move of {finding.change_24h:+.1f}% — chase risk.",
            })

        risks = [f for f in finding.flags if f["severity"] == "risk"]
        finding.verdict = "RISK" if risks else ("WATCH" if finding.flags else "CLEAN")
        return finding

    # ------------------------------------------------------------------ 3
    def run(self, limit: int = 6) -> dict:
        started = dt.datetime.now(dt.timezone.utc)
        global_data, global_source = self.cg.global_market()
        trending, trending_source = self.cg.trending()
        candidates, screen_sources = self.screen(limit)
        trending_ids = {c.get("item", {}).get("id") for c in trending}

        findings = []
        excluded = 0
        for row in candidates:
            if len(findings) >= limit:
                break
            finding = self.verify(row)
            if finding.verdict == "SKIP" or "solana" not in finding.platforms:
                excluded += 1
                continue
            if len(finding.platforms) > 2:
                # Bridged/multichain asset: real, but not the Solana-native tail.
                excluded += 1
                continue
            if finding.coin_id in trending_ids:
                finding.flags.append({
                    "code": "trending_now",
                    "severity": "info",
                    "detail": "Also in CoinGecko /search/trending right now.",
                })
                finding.sources.append(trending_source.as_dict())
            findings.append(finding)

        try:
            slot, _ = self.rpc.slot()
        except SolanaError:
            slot = None

        return {
            "generated_at": started.isoformat(timespec="seconds"),
            "duration_s": (dt.datetime.now(dt.timezone.utc) - started).total_seconds(),
            "network": "solana",
            "rpc_slot": slot,
            "market_context": {
                "total_mcap_usd": global_data.get("total_market_cap", {}).get("usd"),
                "mcap_change_24h": global_data.get("market_cap_change_percentage_24h_usd"),
                "active_cryptocurrencies": global_data.get("active_cryptocurrencies"),
                "source": global_source.as_dict(),
            },
            "screen": {
                "category": "solana-ecosystem",
                "min_volume_usd": self.min_volume_usd,
                "rank_window": [self.min_rank, self.max_rank],
                "candidates": len(candidates),
                "excluded_non_native": excluded,
                "sources": [s.as_dict() for s in screen_sources],
            },
            "findings": [f.as_dict() for f in findings],
            "trending": [
                {
                    "name": c.get("item", {}).get("name"),
                    "symbol": c.get("item", {}).get("symbol"),
                    "rank": c.get("item", {}).get("market_cap_rank"),
                }
                for c in trending[:10]
            ],
        }
