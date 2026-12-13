#!/usr/bin/env python3
"""Long Tail Sentinel CLI.

    python3 run.py                 # one brief, 6 tokens
    python3 run.py --limit 10      # wider screen
    python3 run.py --loop 60       # run every 60 minutes forever
    python3 run.py --json          # print the machine-readable brief
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from sentinel.agent import Sentinel
from sentinel.cg import CoinGecko, CoinGeckoError
from sentinel.report import to_markdown, write_outputs
from sentinel.solana import SolanaRPC


def build() -> Sentinel:
    api_key = os.environ.get("COINGECKO_API_KEY") or os.environ.get("COINGECKO_DEMO_API_KEY")
    rpc_url = os.environ.get("SOLANA_RPC_URL")
    rpc = SolanaRPC(endpoints=[rpc_url] + SolanaRPC().endpoints) if rpc_url else SolanaRPC()
    return Sentinel(CoinGecko(api_key=api_key), rpc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Solana long-tail due-diligence agent")
    parser.add_argument("--limit", type=int, default=6, help="tokens to verify per run")
    parser.add_argument("--out", default="out", help="output directory")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    parser.add_argument("--loop", type=int, default=0, metavar="MINUTES", help="repeat forever")
    args = parser.parse_args()

    agent = build()
    while True:
        try:
            report = agent.run(limit=args.limit)
        except CoinGeckoError as exc:
            print(f"coin Gecko unreachable: {exc}", file=sys.stderr)
            if not args.loop:
                return 2
            time.sleep(60)
            continue
        paths = write_outputs(report, args.out)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print(to_markdown(report))
        print(f"\nwrote: {', '.join(paths.values())}", file=sys.stderr)
        if not args.loop:
            return 0
        time.sleep(max(args.loop, 1) * 60)


if __name__ == "__main__":
    raise SystemExit(main())
