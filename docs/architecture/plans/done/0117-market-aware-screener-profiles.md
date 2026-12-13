# 0117 — Market-aware screener profiles (fix empty crypto/forex screens)

> **Status:** won't do (2026-12-13, [ADR-0109](../../adrs/0109-lean-refocus-crypto-chart-analysis.md) — superseded by the lean refocus before any phase shipped; the design is kept as a record only)
> **Created:** 2026-12-06
> **Owner skill(s):** dev, human
> **Related ADRs:** [0009](../../adrs/0009-rewrite-data-layer-in-house.md), [0019](../../adrs/0019-external-http-adapter-resilience.md), [0069](../../adrs/0069-crypto-first-asset-class-positioning.md), [0076](../../adrs/0076-coinbase-usd-native-crypto-source.md), [0104](../../adrs/0104-mcp-tool-surface-granularity.md)

## TL;DR

`screener_query` with `market="crypto"` or `market="forex"` always returns **zero rows**: the request builder sends an equity-only instrument-type clause (`filter2`: stock/DR/fund) for every market. Plan 0116 kept that on purpose to stay identical to the old library, and its close review confirmed the bug live. Removing the clause alone is not enough. Market cap is empty for crypto and forex, so the default `market_cap_basic` sort puts DEX dust first. We replace the one hard-coded request shape with a small **per-market profile** (type clause, fixed conditions, default venue, sort, base columns). Equity markets (`america`, `egypt`) keep today's request byte-for-byte. Crypto becomes **Coinbase USD spot pairs sorted by `market_cap_calc`** (one row per coin: BTC, ETH, USDT, BNB, XRP, SOL…, which matches the app's Coinbase OHLCV source per ADR-0076). Forex becomes **forex pairs sorted by `forex_priority`** (majors first: EURUSD, USDJPY, GBPUSD…). No new MCP tool or parameter.

## Context & problem

- The bug is pre-existing (inherited from `tradingview-screener` 3.2.0 defaults) and was confirmed at the Plan 0116 close (2026-12-06). A no-filter crypto screen returns 0 rows and the america smoke is green. ADR-0069 makes crypto the first-priority asset class, so the screener is effectively broken where it matters most.
- Live probes run at that close show what each market needs (all against `scanner.tradingview.com/{market}/scan`):

| Request shape | Result |
|---|---|
| crypto, current `filter2` | 0 rows |
| crypto, no `filter2`, sort `market_cap_basic` | 48,712 rows, `market_cap_basic` null on every row, DEX dust first |
| crypto, `type=spot`, sort `24h_vol_cmc` or `crypto_total_rank` | dominated by PancakeSwap/Uniswap junk (both fields mostly null) |
| crypto, `type=spot`, sort `market_cap_calc` desc | BTC, ETH, USDT… but repeated once per venue |
| crypto, `type=spot` + `exchange=COINBASE` + `currency=USD`, sort `market_cap_calc` desc | 399 rows, one per coin: BTCUSD, ETHUSD, USDTUSD, BNBUSD, XRPUSD, SOLUSD, HYPEUSD, ZECUSD |
| forex, sort `volume` | exotic crosses first (tick volume is meaningless) |
| forex, `type=forex`, sort `forex_priority` asc | EURUSD, USDJPY, GBPUSD, AUDUSD, USDCAD, USDCNY, USDCHF, EURGBP |

## Decision

Add a frozen, module-level `MarketProfile` table to `data/adapters/_tradingview_scan.py`, keyed by market. Each profile carries: base columns, fixed conditions (always sent), a default venue (an `exchange` condition used only when the caller doesn't name one), the optional `filter2` clause, whether the `is_primary` fallback applies, and the sort. `build_scan_request` takes the profile from `market` and stays pure. The adapter's `_BASE_COLUMNS` moves into the profiles.

Rejected (2026-12-06 interview): **filter-only** (just drop `filter2` for crypto/forex), because results come back in a meaningless order; and **a caller-facing `sort` parameter on `screener_query`**, because it widens the MCP surface for a need that per-market defaults already cover (ADR-0104 budget). It can be revisited if a real use asks for it. Crypto scope is **spot on a major venue**, not all spot or everything, so DEX dust and duplicate perp listings stay out. No new ADR: this is a data-adapter correction inside ADR-0009's in-house data layer, and the rejected options are recorded here.

## Architecture diagram

```mermaid
flowchart LR
    subgraph sidecar[Python sidecar]
        tool[screener_query MCP tool] --> adapter[TradingViewScreenerAdapter<br/>validate / conditions / parse]
        adapter --> builder[build_scan_request]
        builder --> profiles[(MARKET_PROFILES<br/>america · egypt · crypto · forex)]
        adapter --> http[ResilientHttpClient]
    end
    http -->|POST JSON| tv[(scanner.tradingview.com/&lbrace;market&rbrace;/scan)]
```

## Implementation phases

### Phase 1 — Per-market profiles in the scan builder
- **Owner skill:** dev
- **What:** Introduce `MarketProfile` + `MARKET_PROFILES`, route `build_scan_request` and the adapter's column selection through them, and fix crypto/forex while leaving equity requests byte-identical.
- **Files touched:** `src/market_analyser/data/adapters/_tradingview_scan.py`, `src/market_analyser/data/adapters/tradingview_screener.py` (columns from the profile; add `market_cap_calc` to `_SUPPORTED_FILTER_FIELDS`; make `TV_OPERATIONS` read-only via `MappingProxyType`, the 0116 close nit), `src/market_analyser/api/mcp_tools/screener_query.py` (tool description only: name the per-market defaults and that crypto filters by `market_cap_calc`, not `market_cap_basic`), `tests/data/fixtures/tradingview_scan_payloads.json`, `tests/data/test_tradingview_scan_payload.py`, `docs/reference/` (regenerated).
- **Profiles (normative):**
  - `america`, `egypt`: exactly today's request: base columns `name, close, change, volume, market_cap_basic, RSI, exchange`; `filter2` = the existing equity type clause; `is_primary` fallback when no conditions; sort `market_cap_basic desc`; no fixed conditions or default venue.
  - `crypto`: base columns `name, close, change, volume, market_cap_calc, RSI, exchange`; fixed conditions `type equal spot`, `currency equal USD`; default venue `COINBASE`; no `filter2`; no `is_primary`; sort `market_cap_calc desc`.
  - `forex`: base columns `name, close, change, RSI, exchange` (no market-cap column, which is always null for forex; `volume` is tick volume and is dropped from the defaults but stays filterable); fixed condition `type equal forex`; no default venue; no `filter2`; no `is_primary`; sort `forex_priority asc`.
- **Venue override rule:** the default venue condition is sent only when the caller supplies neither the `exchange=` argument nor an `exchange` key in `filters`. Otherwise the caller's venue replaces it rather than being ANDed with it, so `exchange="BINANCE"` on crypto returns Binance USD spot pairs, not zero rows. Fixed conditions come first in `filter`, then caller conditions, then the venue condition, in a stable order.
- **Done when:**
  - Every `america`/`egypt` golden case from Plan 0116 still matches byte for byte, unchanged in the fixture. This defends "no equity behavior change".
  - The crypto/forex golden cases are **deliberately re-captured** from the new builder (fixture header records `captured_from: "in-house builder, Plan 0117"` for those cases). A test asserts their bodies contain no `filter2` and carry the profile's fixed conditions and sort.
  - Tests cover the venue override: crypto with no exchange sends `exchange equal COINBASE`. Crypto with `exchange="BINANCE"` sends exactly one exchange condition (BINANCE). Crypto with `filters={"exchange": "KRAKEN"}` sends exactly one (KRAKEN).
  - A test asserts the adapter's parsed row `fields` keys equal the profile's base columns (plus appended filter fields) for each market. A crypto row therefore carries `market_cap_calc` and a forex row carries no market-cap key.
  - `MARKET_PROFILES` covers exactly `_SUPPORTED_MARKETS` (a test pins the key sets equal, so adding a market without a profile fails).
  - Mutating `TV_OPERATIONS` raises `TypeError`. The builder still returns fresh dicts (the existing independence test extended to the crypto profile).
  - `uv run python -m market_analyser.apiref` diff is limited to the `screener_query` description; committed alongside.
  - Full pre-push chain green.

### Phase 2 — Live smoke
- **Owner skill:** human
- **What:** Confirm against the real scanner, through Claude Code, that each market now returns meaningful rows.
- **Done when:** `uv run pytest -m network tests/data/test_tradingview_screener_live.py` passes, and from Claude Code: `screener_query` crypto, no filters, limit 10 returns BTCUSD first and every row from Coinbase. Crypto `{"RSI": {"lt": 30}}` returns 1 or more rows, or an honest empty result if nothing is oversold (record which). Forex, no filters, limit 10 returns EURUSD first. America `{"RSI": {"lt": 30}}` behaves as before (1 or more rows, base columns populated).

## Data shapes

```python
# illustrative — final names are dev's call
@dataclass(frozen=True, slots=True)
class MarketProfile:
    base_columns: tuple[str, ...]
    fixed_conditions: tuple[tuple[str, str, Any], ...]   # always sent, first
    default_venue: str | None                              # exchange, unless caller names one
    equity_type_filter2: bool                              # send the stock/DR/fund clause
    is_primary_fallback: bool                              # send is_primary when no conditions
    sort_by: str
    sort_order: Literal["asc", "desc"]

MARKET_PROFILES: Mapping[str, MarketProfile]  # MappingProxyType; keys == _SUPPORTED_MARKETS
```

## Risks & open questions

- **Coinbase-only default narrows the crypto universe** to about 400 USD pairs. Long-tail tokens listed only on Binance or OKX disappear from the default screen. Mitigation: the venue override (`exchange="BINANCE"`) reaches them. This is the scope the user chose ("spot, major venues"). A multi-venue allowlist sends duplicate rows per coin (probed), so it is not the default.
- **`market_cap_calc`, `forex_priority` and `currency` are undocumented scanner fields**, the same reverse-engineered-endpoint risk as everything else here (ADR-0009). The live test plus phase 2 smoke are the tripwire. If a field disappears, the symptom is a bad order or an upstream error, never fabricated rows.
- **Stablecoins rank near the top of crypto screens** (USDT third by `market_cap_calc`). They are real market facts, so we keep them. Excluding them would be an opinionated filter; the agent can filter `change`/`close` itself.
- **Per-market base columns change the crypto/forex row field sets.** No downstream consumer reads `market_cap_basic` from crypto rows today (it was always null, and the screen returned nothing). The tool description and apiref regen make the change visible.

## What this plan does NOT do

- Add a `sort` (or `venue_set`) parameter to `screener_query`.
- Add markets beyond the four supported, or change the filter DSL/operators.
- Exclude stablecoins or dedupe across venues when a caller overrides the venue.
- Touch the `screen`-adjacent analyst skills. The `market-analyst` skill already lists `screener_query`; crypto screening behavior is self-described in the tool description.
