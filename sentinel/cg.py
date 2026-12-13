"""CoinGecko API client (free/Demo tier, optional Analyst key).

Every request records the exact URL it used so the report can cite the source
of each figure. Endpoints used (all public v3, available on the free tier):

  /coins/markets      - screening universe (category=solana-ecosystem)
  /coins/{id}         - full metadata incl. platform (mint) addresses
  /search/trending    - attention signal
  /global             - market context for the brief header
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

BASE = "https://api.coingecko.com/api/v3"
USER_AGENT = "longtail-sentinel/0.1 (+https://github.com/belenkompani/longtail-sentinel)"


class CoinGeckoError(RuntimeError):
    pass


@dataclass
class Source:
    """A figure together with the URL it came from."""

    label: str
    url: str

    def as_dict(self) -> dict:
        return {"label": self.label, "url": self.url}


@dataclass
class CoinGecko:
    api_key: str | None = None
    min_interval: float = 11.0
    timeout: float = 20.0
    _last_call: float = field(default=0.0, init=False)

    # ---- transport -------------------------------------------------------
    def _get(self, path: str, params: dict | None = None) -> tuple[dict, str]:
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{BASE}{path}" + (f"?{query}" if query else "")
        wait = self.min_interval - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self.api_key:
            # Demo/Analyst plans authenticate with the `x-cg-demo-api-key` header.
            headers["x-cg-demo-api-key"] = self.api_key
        for attempt in (1, 2, 3, 4):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self._last_call = time.time()
                return payload, url
            except urllib.error.HTTPError as exc:
                self._last_call = time.time()
                if exc.code in (429, 500, 502, 503) and attempt < 4:
                    # Unauthenticated free tier throttles hard; back off in minutes.
                    time.sleep(35 * attempt if exc.code == 429 else 6 * attempt)
                    continue
                raise CoinGeckoError(f"{exc.code} for {url}: {exc.read()[:200]!r}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:  # DNS / reset / timeout
                self._last_call = time.time()
                if attempt < 4:
                    time.sleep(4 * attempt)
                    continue
                raise CoinGeckoError(f"network failure for {url}: {exc}") from exc
        raise CoinGeckoError(f"unreachable: {url}")

    # ---- endpoints -------------------------------------------------------
    def markets(self, category: str = "solana-ecosystem", per_page: int = 100,
                order: str = "market_cap_desc", page: int = 1) -> tuple[list[dict], Source]:
        data, url = self._get(
            "/coins/markets",
            {
                "vs_currency": "usd",
                "category": category,
                "order": order,
                "per_page": per_page,
                "page": page,
                "sparkline": "false",
                "price_change_percentage": "1h,24h,7d,30d",
            },
        )
        return data, Source(f"CoinGecko /coins/markets category={category}", url)

    def coin(self, coin_id: str) -> tuple[dict, Source]:
        data, url = self._get(
            f"/coins/{urllib.parse.quote(coin_id)}",
            {
                "localization": "false",
                "tickers": "false",
                "market_data": "true",
                "community_data": "true",
                "developer_data": "false",
                "sparkline": "false",
            },
        )
        return data, Source(f"CoinGecko /coins/{coin_id}", url)

    def trending(self) -> tuple[list[dict], Source]:
        data, url = self._get("/search/trending")
        return data.get("coins", []), Source("CoinGecko /search/trending", url)

    def global_market(self) -> tuple[dict, Source]:
        data, url = self._get("/global")
        return data.get("data", {}), Source("CoinGecko /global", url)
