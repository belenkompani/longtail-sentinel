"""Solana RPC client — reads the onchain truth about an SPL token mint.

Public endpoints verified from this host on 2026-12-13:
  https://solana-rpc.publicnode.com  -> getAccountInfo(jsonParsed) OK
  https://api.mainnet-beta.solana.com -> rate limited / method restricted
The client walks the endpoint list and keeps the first one that answers.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

DEFAULT_ENDPOINTS = [
    "https://solana-rpc.publicnode.com",
    "https://api.mainnet-beta.solana.com",
    "https://solana-mainnet.rpc.extrnode.com",
]


class SolanaError(RuntimeError):
    pass


@dataclass
class SolanaRPC:
    endpoints: list[str] = field(default_factory=lambda: list(DEFAULT_ENDPOINTS))
    timeout: float = 20.0
    _endpoint: str | None = field(default=None, init=False)

    def _call(self, method: str, params: list) -> tuple[dict, str]:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        tried = ([self._endpoint] if self._endpoint else []) + [
            e for e in self.endpoints if e != self._endpoint
        ]
        last_error: Exception | None = None
        for endpoint in tried:
            req = urllib.request.Request(
                endpoint, data=body, headers={"Content-Type": "application/json"}
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    reply = json.loads(resp.read().decode("utf-8"))
                if "error" in reply:
                    raise SolanaError(f"{method}: {reply['error']}")
                self._endpoint = endpoint
                return reply["result"], endpoint
            except (urllib.error.URLError, TimeoutError, SolanaError, KeyError) as exc:
                last_error = exc
                time.sleep(1.0)
                continue
        raise SolanaError(f"{method} failed on all endpoints: {last_error}")

    def mint_info(self, address: str) -> tuple[dict, str]:
        """Mint account state: decimals, supply, mint/freeze authorities."""
        result, endpoint = self._call(
            "getAccountInfo", [address, {"encoding": "jsonParsed"}]
        )
        value = result.get("value")
        if not value:
            raise SolanaError(f"no mint account at {address}")
        parsed = value["data"]["parsed"]["info"]
        return (
            {
                "address": address,
                "program": value.get("program"),
                "space": value.get("space"),
                "rent_lamports": value.get("rentExemptReserve") or value.get("lamports"),
                "decimals": parsed.get("decimals"),
                "supply_raw": parsed.get("supply"),
                "mint_authority": parsed.get("mintAuthority"),
                "freeze_authority": parsed.get("freezeAuthority"),
                "is_initialized": parsed.get("isInitialized"),
            },
            endpoint,
        )

    def slot(self) -> tuple[int, str]:
        result, endpoint = self._call("getSlot", [])
        return int(result["result"] if isinstance(result, dict) else result), endpoint
