"""Rendering of a Sentinel run: grounded Markdown brief + static HTML board."""

from __future__ import annotations

import html
import json


def _fmt(value, pattern="{:.4g}", dash="—"):
    if value is None:
        return dash
    try:
        return pattern.format(value)
    except (TypeError, ValueError):
        return str(value)


def _human(value) -> str:
    """1766000000000 -> 1.77T, 20884 -> 20,884."""
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    for limit, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(v) >= limit:
            return f"{v / limit:.2f}{suffix}"
    return f"{v:,.0f}"


def _pct(value):
    return _fmt(value, "{:+.1f}%")


def _short(label: str, keep: int = 46) -> str:
    """Display label without the query string, so a source link stays one line."""
    text = str(label).split("?", 1)[0]
    return text if len(text) <= keep else text[: keep - 1] + "…"


def _links(sources):
    return " ".join(
        f'<a href="{html.escape(s["url"])}" rel="noopener" title="{html.escape(s["label"])}">'
        f'{html.escape(_short(s["label"]))}</a>'
        for s in sources
    )


def _md_links(sources) -> str:
    return " · ".join(f'[{_short(s["label"])}]({s["url"]})' for s in sources) or "—"


def to_markdown(report: dict) -> str:
    ctx = report["market_context"]
    lines = [
        "# Long Tail Sentinel — Solana long-tail brief",
        "",
        f"Generated {report['generated_at']} UTC · RPC slot `{report['rpc_slot']}` · "
        f"{report['duration_s']:.0f}s run",
        "",
        f"Market: total mcap ${_human(ctx['total_mcap_usd'])} ({_pct(ctx['mcap_change_24h'])} 24h), "
        f"{_human(ctx['active_cryptocurrencies'])} tracked assets. "
        f"Source: [{ctx['source']['label']}]({ctx['source']['url']})",
        "",
        f"Screen: category `{report['screen']['category']}`, rank window "
        f"{report['screen']['rank_window'][0]}–{report['screen']['rank_window'][1]}, "
        f"min 24h volume ${_human(report['screen']['min_volume_usd'])}, "
        f"{report['screen']['candidates']} candidates.",
        "",
        "| Token | Rank | Price | 24h | 7d | Vol/MCap | Mint authority | Freeze authority | Verdict |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for f in report["findings"]:
        chain = f.get("onchain") or {}
        lines.append(
            "| {sym} | {rank} | {price} | {c24} | {c7} | {liq} | {mint} | {freeze} | **{verdict}** |".format(
                sym=f"`{f['symbol']}`",
                rank=f.get("rank") or "—",
                price=_fmt(f.get("price_usd")),
                c24=_pct(f.get("change_24h")),
                c7=_pct(f.get("change_7d")),
                liq=_fmt(f.get("liquidity_ratio"), "{:.3f}"),
                mint="live" if chain.get("mint_authority") else ("revoked" if chain else "—"),
                freeze="live" if chain.get("freeze_authority") else ("revoked" if chain else "—"),
                verdict=f.get("verdict"),
            )
        )
    lines += ["", "## Findings in detail", ""]
    for f in report["findings"]:
        lines.append(f"### {f['name']} (`{f['symbol']}`) — {f['verdict']}")
        if f.get("mint_address"):
            lines.append(f"- Mint: `{f['mint_address']}` ([explorer](https://solscan.io/token/{f['mint_address']}))")
        chain = f.get("onchain") or {}
        if chain:
            lines.append(
                f"- Onchain: decimals {chain.get('decimals')}, supply {_human(chain.get('supply'))}, "
                f"mint authority `{chain.get('mint_authority') or 'revoked'}`, "
                f"freeze authority `{chain.get('freeze_authority') or 'revoked'}`"
            )
        for flag in f.get("flags", []):
            lines.append(f"- **{flag['severity']}** · {flag['code']}: {flag['detail']}")
        if not f.get("flags"):
            lines.append("- No risk flags under the documented rules.")
        lines.append(f"- Sources: {_md_links(f.get('sources', []))}")
        lines.append("")
    lines += [
        "## Method",
        "",
        "1. Screen the `solana-ecosystem` category on CoinGecko, drop stables/wrappers/majors, "
        "keep the long tail with real 24h volume.",
        "2. For each candidate pull full CoinGecko metadata and the Solana mint address.",
        "3. Read the mint account straight from a Solana RPC node — decimals, supply, "
        "mint authority, freeze authority.",
        "4. Apply the documented rules (see README) and label the token CLEAN / WATCH / RISK.",
        "",
        "Every figure links back to the exact endpoint that produced it. Nothing is generated from memory.",
        "",
        "Data provided by [CoinGecko API](https://www.coingecko.com/en/api).",
        "",
    ]
    return "\n".join(lines)


def to_html(report: dict) -> str:
    ctx = report["market_context"]
    rows = []
    for f in report["findings"]:
        chain = f.get("onchain") or {}
        flags = "".join(
            f'<li class="{html.escape(fl["severity"])}"><b>{html.escape(fl["code"])}</b> — '
            f'{html.escape(fl["detail"])}</li>'
            for fl in f.get("flags", [])
        ) or '<li class="ok">no flags under the documented rules</li>'
        mint = f.get("mint_address") or ""
        rows.append(
            f"""<article class="card {html.escape(str(f.get('verdict','')).lower())}">
  <header>
    <h3>{html.escape(str(f.get('name')))} <span class="sym">{html.escape(str(f.get('symbol')))}</span></h3>
    <span class="verdict">{html.escape(str(f.get('verdict')))}</span>
  </header>
  <ul class="metrics">
    <li><span>price</span><b>{_fmt(f.get('price_usd'))}</b></li>
    <li><span>rank</span><b>{f.get('rank') or '—'}</b></li>
    <li><span>24h</span><b>{_pct(f.get('change_24h'))}</b></li>
    <li><span>7d</span><b>{_pct(f.get('change_7d'))}</b></li>
    <li><span>vol/mcap</span><b>{_fmt(f.get('liquidity_ratio'), '{:.3f}')}</b></li>
    <li><span>from ATH</span><b>{_pct(f.get('ath_change'))}</b></li>
    <li><span>decimals</span><b>{chain.get('decimals', '—')}</b></li>
    <li><span>supply</span><b>{_human(chain.get('supply'))}</b></li>
    <li><span>mint auth</span><b>{'live' if chain.get('mint_authority') else 'revoked'}</b></li>
    <li><span>freeze auth</span><b>{'live' if chain.get('freeze_authority') else 'revoked'}</b></li>
  </ul>
  <ul class="flags">{flags}</ul>
  <footer>
    {('<a href="https://solscan.io/token/' + html.escape(mint) + '">mint on Solscan</a>' if mint else '')}
    {_links(f.get('sources', []))}
  </footer>
</article>"""
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Long Tail Sentinel — Solana long-tail brief</title>
<style>
:root {{ color-scheme: dark; --bg:#0b0f14; --card:#131a22; --line:#1f2a36; --fg:#e6edf3; --dim:#8b98a5;
        --risk:#ff5c5c; --warn:#ffb454; --ok:#4ec98a; --info:#5aa9ff; }}
* {{ box-sizing:border-box }}
body {{ margin:0; padding:32px 20px 64px; background:var(--bg); color:var(--fg);
       font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }}
.wrap {{ max-width:1080px; margin:0 auto }}
h1 {{ font-size:28px; margin:0 0 6px }}
.sub {{ color:var(--dim); margin:0 0 22px }}
.strip {{ display:flex; gap:18px; flex-wrap:wrap; background:var(--card); border:1px solid var(--line);
         border-radius:12px; padding:14px 18px; margin-bottom:26px }}
.strip div {{ display:flex; flex-direction:column }}
.strip span {{ color:var(--dim); font-size:12px; text-transform:uppercase; letter-spacing:.06em }}
.strip b {{ font-size:17px }}
.grid {{ display:grid; gap:16px; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)) }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px }}
.card.risk {{ border-color:#5a2626 }} .card.clean {{ border-color:#1f4d38 }}
.card header {{ display:flex; justify-content:space-between; align-items:baseline; gap:10px }}
.card h3 {{ margin:0; font-size:17px }} .sym {{ color:var(--dim); font-size:13px }}
.verdict {{ font-size:12px; font-weight:700; letter-spacing:.08em }}
.card.risk .verdict {{ color:var(--risk) }} .card.watch .verdict {{ color:var(--warn) }}
.card.clean .verdict {{ color:var(--ok) }} .card.skip .verdict, .card.unverified .verdict {{ color:var(--dim) }}
.metrics {{ list-style:none; margin:12px 0; padding:0; display:grid; gap:2px 14px;
           grid-template-columns:repeat(2,1fr); font-size:13px }}
.metrics li {{ display:flex; justify-content:space-between; border-bottom:1px dotted var(--line); padding:3px 0 }}
.metrics span {{ color:var(--dim) }}
.flags {{ list-style:none; margin:10px 0; padding:0; font-size:13px }}
.flags li {{ padding:3px 0 3px 10px; border-left:3px solid var(--info) }}
.flags li.risk {{ border-color:var(--risk) }} .flags li.warn {{ border-color:var(--warn) }}
.flags li.ok {{ border-color:var(--ok) }}
footer {{ margin-top:12px; font-size:12px; color:var(--dim); word-break:break-word }}
a {{ color:var(--info); text-decoration:none }} a:hover {{ text-decoration:underline }}
.method {{ margin-top:34px; color:var(--dim); font-size:13px }}
.method ol {{ padding-left:18px }}
</style></head><body><div class="wrap">
<h1>Long Tail Sentinel</h1>
<p class="sub">Autonomous due-diligence agent for the Solana long tail — CoinGecko data,
verified against the Solana ledger. Generated {html.escape(report['generated_at'])} UTC.</p>
<div class="strip">
  <div><span>total mcap</span><b>${_human(ctx['total_mcap_usd'])}</b></div>
  <div><span>mcap 24h</span><b>{_pct(ctx['mcap_change_24h'])}</b></div>
  <div><span>assets tracked</span><b>{_human(ctx['active_cryptocurrencies'])}</b></div>
  <div><span>rpc slot</span><b>{report['rpc_slot']}</b></div>
  <div><span>tokens checked</span><b>{len(report['findings'])}</b></div>
</div>
<div class="grid">{''.join(rows)}</div>
<div class="method">
  <b>How this brief is produced</b>
  <ol>
    <li>Screen the <code>solana-ecosystem</code> category on CoinGecko; drop stables, wrappers and majors;
        keep rank {report['screen']['rank_window'][0]}–{report['screen']['rank_window'][1]} with 24h volume
        above ${_human(report['screen']['min_volume_usd'])}.</li>
    <li>Pull full CoinGecko metadata and the Solana mint address for each candidate.</li>
    <li>Read the mint account from a Solana RPC node: decimals, supply, mint authority, freeze authority.</li>
    <li>Apply the documented rules and label CLEAN / WATCH / RISK. Every figure links to its source.</li>
  </ol>
  <p>Data provided by <a href="https://www.coingecko.com/en/api">CoinGecko API</a>.
     <a href="docs/demo.html">Watch the 1:55 demo</a> &middot;
     <a href="https://github.com/belenkompani/longtail-sentinel">source code</a></p>
</div>
</div></body></html>"""


def write_outputs(report: dict, out_dir: str) -> dict:
    import os

    os.makedirs(out_dir, exist_ok=True)
    stamp = report["generated_at"].replace(":", "").replace("+0000", "")
    paths = {
        "json": os.path.join(out_dir, f"brief-{stamp}.json"),
        "markdown": os.path.join(out_dir, f"brief-{stamp}.md"),
        "html": os.path.join(out_dir, "index.html"),
        "latest": os.path.join(out_dir, "latest.json"),
    }
    with open(paths["json"], "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
    with open(paths["latest"], "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
    with open(paths["markdown"], "w", encoding="utf-8") as fh:
        fh.write(to_markdown(report))
    with open(paths["html"], "w", encoding="utf-8") as fh:
        fh.write(to_html(report))
    return paths
