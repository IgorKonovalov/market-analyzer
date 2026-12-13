# Plans

One file per plan (`NNNN-<slug>.md`), authored by `architect`, implemented by the skill named on each phase. Closed plans live in [`done/`](done); the architect moves them there. The plan file and `git log` are the source of truth; this index is a view. The pre-refocus index (38k words of roster history, execution orders and program notes) is archived at [`done/_index-archive-2026-12.md`](done/_index-archive-2026-12.md).

## Active

| # | Plan | Status | One line |
|---|------|--------|----------|
| 0118 | [Lean refocus, part 1: prune to crypto chart analysis + position risk](0118-lean-refocus-prune.md) | in-progress | Prune in place per [ADR-0109](../adrs/0109-lean-refocus-crypto-chart-analysis.md): 59 → 27 tools, 14 → 4 views, 9 → 3 skills; add `positions`, `position_risk`, four alert kinds. Phases 0b–8 pending; 0b (lean skills) runs before the code cut. |
| 0119 | [Lean refocus, part 2: classical-charting methodology](0119-classical-charting-methodology.md) | draft | Detectors, checklist `trade_plan` (ADR-0110, phase 0), concept-card knowledge base in the private skills repo. Depends on 0118. |

Order: 0118 phases 0b → 8, then 0119 phases 0 → 6. Nothing else is in flight.

## Conventions

- **Numbering:** sequential, four digits, independent for plans and ADRs. **Next free plan: 0120. Next free ADR: 0111** (0110 is reserved by Plan 0119). Glob before drafting.
- **Per-phase state** lives in each plan's `## Implementation log` (one row per phase: owner, state, commit; written by the phase's owner skill inside the phase's commit, with deviations in the row). This index carries plan-level status only.
- **Status vocabulary:** `draft` → `in-progress` → `done`; or `won't do (ADR-NNNN)` / `abandoned` for plans closed without shipping.
- **Owner-skill vocabulary (one tag per phase):** `architect` (docs under `docs/architecture/`), `dev` (Python sidecar and `desktop/`), `skill-creator` (the private skills repo: skills, hooks, CLAUDE.md), `human` (what no agent can do: live smokes, credentials, review against source material). ADR-0109 shrank this from the seven values of ADR-0108; `ui-builder` is `dev`.
- **Close:** architect reviews the whole plan once, flips `Status:` to `done` with a one-line summary, `git mv`s the file to `done/`, updates the row here. No spec reconciliation, no API-reference regeneration, no version bump per plan.
- **Commits:** one per phase, conventional-commit, explicit-path staging, never push (the owner pushes).

## Closed

| # | Plan | Status |
|---|------|--------|
| 0001 | [Bootstrap: Electron + Python sidecar walking skeleton with OHLCV chart for one symbol](done/0001-bootstrap.md) | done |
| 0002 | [Strategy interface and contracts module](done/0002-strategy-interface.md) | done |
| 0003 | [Excise vendored upstream and rewrite Yahoo data path](done/0003-excise-vendored-upstream.md) | done |
| 0004 | [Bootstrap review follow-ups: cache coverage, secret rotation, security hardening, renderer DX](done/0004-bootstrap-review-followups.md) | done |
| 0005 | [Dependency discipline (cooldown + manifest pinning)](done/0005-dependency-cooldown.md) | done |
| 0006 | [Annotations via MCP: thin layer + chart markers](done/0006-annotations-via-mcp.md) | done |
| 0007 | [Live agent-driven viewer: standalone sidecar + SSE + `show_*` tools](done/0007-live-agent-driven-viewer.md) | done |
| 0008 | [Backtest engine v1: pure core, MCP tool, and live results view](done/0008-backtest-engine-v1.md) | done |
| 0009 | [Resilience module + TradingView screener adapter](done/0009-resilience-and-tradingview-screener.md) | done |
| 0010 | [RSS news adapter + per-headline VADER sentiment](done/0010-news-and-vader-sentiment.md) | done |
| 0011 | [Crypto Fear & Greed index (Alternative.me)](done/0011-fear-and-greed-indices.md) | done |
| 0012 | [StockTwits per-symbol sentiment](done/0012-stocktwits-sentiment.md) | done |
| 0013 | [Auto-backfill on cache miss: contract honesty, `backfill_ohlcv` tool, async + events](done/0013-auto-backfill-on-cache-miss.md) | done |
| 0014 | [Interactive chart + agent-mode toggle: bidirectional MCP via resources + notifications](done/0014-interactive-chart-and-agent-mode.md) | done |
| 0015 | [`pnpm dev:all`: one-command sidecar + Electron + `.mcp.json` sync](done/0015-pnpm-dev-all.md) | done |
| 0016 | [Golden-path smoke for shipped functionality](done/0016-golden-path-smoke.md) | done |
| 0017 | [Consolidate MCP tool registration](done/0017-consolidate-mcp-tool-registration.md) | done |
| 0018 | [Technical-analysis surface (`analysis/`): indicators + candlestick patterns + condition snapshot](done/0018-technical-analysis-surface.md) | done |
| 0019 | [Live quote: implement `get_quote` + `quote_for` MCP tool](done/0019-live-quote.md) | done |
| 0020 | [Extended backtest metrics + walk-forward evaluation + strategy-comparison leaderboard](done/0020-backtest-metrics-walk-forward.md) | done |
| 0021 | [Multi-timeframe alignment + volume scanners](done/0021-multi-timeframe-and-volume-scanners.md) | done |
| 0022 | [Macro context: Bitcoin market pulse + global market snapshot](done/0022-macro-context.md) | done |
| 0023 | [News view in the app interface](done/0023-news-view-in-app.md) | done |
| 0024 | [Symbol search and autocomplete](done/0024-symbol-search-and-autocomplete.md) | done |
| 0025 | [Timeframe expansion: 15m + 4h + weekly (with in-house 4h resampling)](done/0025-timeframe-expansion.md) | done |
| 0026 | [Live-signal evaluator](done/0026-live-signal-evaluator.md) | done |
| 0027 | [Volume bars in the chart + volume-aware analysis](done/0027-volume-bars-and-analysis.md) | done |
| 0028 | [Data-layer boundary & extensibility hardening](done/0028-data-layer-boundary-hardening.md) | done |
| 0029 | [CandlestickChart decomposition](done/0029-candlestick-chart-decomposition.md) | done |
| 0030 | [Lazy historical loading (scroll-left to fetch older bars)](done/0030-lazy-historical-loading.md) | done |
| 0031 | [Yahoo absolute-range fetch (`period1`/`period2`)](done/0031-yahoo-absolute-range-fetch.md) | done |
| 0032 | [DeFi wallet discovery (paste an address → see positions)](done/0032-defi-wallet-discovery.md) | done |
| 0033 | [UI theme control + visual polish](done/0033-ui-theme-and-visual-polish.md) | done |
| 0034 | [DeFi deep adapters: LP tick/fee detail (Uniswap-v3 / Aerodrome)](done/0034-defi-deep-lp-detail.md) | done |
| 0035 | [DeFi P&L: decoded tx-history ingestion + transaction-replay reconstruction](done/0035-defi-pnl-reconstruction.md) | done |
| 0036 | [Forecasting subsystem foundation](done/0036-forecasting-subsystem-foundation.md) | done |
| 0037 | [Forecast UI surface](done/0037-forecast-ui-surface.md) | done |
| 0038 | [Advisor layer (the app may recommend, not act)](done/0038-advisor-layer.md) | done |
| 0039 | [Advisor UI surface (recommendations view)](done/0039-advisor-ui-surface.md) | done |
| 0040 | [Polymarket odds read adapter](done/0040-polymarket-odds-adapter.md) | done |
| 0041 | [Cross-venue portfolio aggregation](done/0041-cross-venue-portfolio-aggregation.md) | done |
| 0042 | [DeFi position risk & forecast (conditional facts)](done/0042-defi-position-risk-forecast.md) | done |
| 0043 | [Portfolio UI surface](done/0043-portfolio-ui-surface.md) | done |
| 0044 | [Execution skeleton (venue-independent machinery)](done/0044-execution-skeleton.md) | won't do |
| 0045 | [Binance USDⓈ-M Futures testnet adapter](done/0045-binance-futures-testnet-adapter.md) | won't do |
| 0046 | [Pending-order queue + human-confirm UX](done/0046-pending-order-confirm-ux.md) | won't do |
| 0047 | [Smoke-run data-layer fixes + chart legend, timeframe & live-price UX](done/0047-bar-upsert-mtf-degrade-and-chart-legend.md) | done |
| 0048 | [Fix Slipstream staked-CL deep read (gauge indirection)](done/0048-slipstream-staked-cl-deep-read.md) | done |
| 0049 | [Chart workstream: pattern sweep + spans, view-stability fixes, live price & Supertrend overlay](done/0049-pattern-sweep-and-span-rendering.md) | done |
| 0050 | [Agent-surface fixes: backtest fetch, OHLCV paging, monthly timeframe, forecast honesty, RSI stop](done/0050-agent-surface-fixes.md) | done |
| 0051 | [First-class support/resistance levels](done/0051-support-resistance-levels.md) | done |
| 0052 | [Classical chart patterns: detection, rendering, analytics](done/0052-classical-chart-patterns.md) | done |
| 0053 | [Short-selling support in the strategy + backtest contract](done/0053-short-selling-support.md) | done |
| 0054 | [Chart-pattern breakout strategy + backtest](done/0054-chart-pattern-breakout-strategy.md) | done |
| 0055 | [Cycle & macro time-series spine](done/0055-cycle-macro-series-spine.md) | done |
| 0056 | [Binance derivatives data: funding rate + open interest](done/0056-binance-derivatives-data.md) | done |
| 0057 | [On-chain valuation metrics: MVRV, SOPR, realized cap](done/0057-onchain-valuation-metrics.md) | done |
| 0058 | [Binance klines as a second OHLCV source](done/0058-binance-klines-ohlcv.md) | done |
| 0059 | [Forecast feature-set v2: exogenous crypto features + multi-horizon](done/0059-forecast-feature-set-v2.md) | done |
| 0060 | [Watchlist alerting loop](done/0060-watchlist-alerting-loop.md) | done |
| 0061 | [Metric-store self-warming + honest starved-forecast fallback](done/0061-metric-store-self-warming.md) | done |
| 0062 | [Tiered forecast feature sets (v2-deep) + the v1-vs-v2 evaluation, unblocked](done/0062-tiered-forecast-feature-sets.md) | done |
| 0063 | [Forecast & recommendation explainability](done/0063-forecast-recommendation-explainability.md) | done |
| 0064 | [Chart-pattern trendlines: render, decouple, recompute](done/0064-chart-pattern-trendline-rendering.md) | done |
| 0065 | [Glossary hover-explanations for the forecast, recommendation & condition surfaces](done/0065-glossary-hover-explanations.md) | done |
| 0066 | [Advisor forecast unification: one tiered forecast for the recommendation](done/0066-advisor-tiered-forecast-unification.md) | done |
| 0067 | [Trendline pattern identification: colour by type, de-clutter, hover + grouped legend](done/0067-trendline-pattern-identification.md) | done |
| 0068 | [Chart style settings: user-overridable colours, line widths, and candle type](done/0068-chart-style-settings.md) | done |
| 0069 | [Russian localization (full parity)](done/0069-russian-localization.md) | done |
| 0070 | [Sidecar API reference generator](done/0070-sidecar-api-reference-generator.md) | done |
| 0071 | [Candlestick pattern legend + declutter, and disambiguate the two scan buttons](done/0071-candlestick-pattern-legend-declutter.md) | done |
| 0072 | [Codebase remediation (2026-07-09 audit sweep)](done/0072-codebase-remediation-audit-2026-07.md) | done |
| 0073 | [Ichimoku Cloud indicator: analysis surface, trend-classification input, and chart render](done/0073-ichimoku-cloud-indicator.md) | done |
| 0074 | [Technical-read advisory tier: a single-indicator directional call](done/0074-technical-read-advisory-tier.md) | done |
| 0075 | [Ichimoku strategy + backtest](done/0075-ichimoku-strategy.md) | done |
| 0076 | [OBV chart overlay](done/0076-obv-chart-overlay.md) | done |
| 0077 | [Forecast pivot: volatility + regime-transition forecasting, direction demoted](done/0077-forecast-pivot-volatility-and-regime.md) | done |
| 0078 | [Polymarket convergence screener](done/0078-polymarket-convergence-screener.md) | done |
| 0079 | [Cross-pool discrepancy scanner (DeFi arbitrage evidence layer)](done/0079-cross-pool-discrepancy-scanner.md) | done |
| 0080 | [Advisor recommendation track record (live outcome attribution)](done/0080-recommendation-track-record.md) | done |
| 0081 | [Coinbase as the USD-native crypto OHLCV source](done/0081-coinbase-usd-native-source.md) | done |
| 0082 | [Bollinger Bands + user-originated chart overlay controls](done/0082-bollinger-bands-and-overlay-controls.md) | done |
| 0083 | [Chart-pattern visual fidelity (pattern-by-pattern)](done/0083-chart-pattern-visual-fidelity.md) | done |
| 0084 | [DeFi P&L completeness: Aerodrome gauge events, swap booking, unclaimed rewards](done/0084-defi-pnl-gauge-swap-completeness.md) | done |
| 0085 | [Candlestick pattern explanations](done/0085-candlestick-pattern-explanations.md) | done |
| 0086 | [Concentrated-liquidity pricing via executable quotes (cross-pool scanner v2)](done/0086-concentrated-liquidity-executable-quotes.md) | done |
| 0087 | [DeFi P&L: close the wallet-total gap (Alchemy historical-price fallback + bare-transfer custody classification)](done/0087-defi-pnl-wallet-total-gap.md) | done |
| 0088 | [DeFi P&L: per-LP time-windowed profitability + partial wallet totals](done/0088-defi-pnl-windowed-lp-profitability.md) | done |
| 0089 | [Polymarket market links (open in browser) + explicit sort](done/0089-polymarket-market-links.md) | done |
| 0090 | [Squeeze metric + counter-trend volume decomposition](done/0090-squeeze-and-counter-trend-volume.md) | done |
| 0091 | [Momentum, divergence & money-flow analysis layer](done/0091-momentum-divergence-moneyflow-layer.md) | done |
| 0092 | [Price-structure & levels: Fibonacci, market structure, pivots, anchored VWAP](done/0092-price-structure-and-levels.md) | done |
| 0093 | [DeFi P&L: user-attested dust-token override](done/0093-defi-pnl-dust-token-override.md) | done |
| 0094 | [CL Quoter revert taxonomy: omit thin pools instead of aborting the scan](done/0094-cl-quoter-revert-omit-taxonomy.md) | done |
| 0095 | [lightweight-charts v4 → v5 migration (real panes substrate)](done/0095-lightweight-charts-v5-migration.md) | done |
| 0096 | [Chart & app declutter](done/0096-chart-and-app-declutter.md) | done |
| 0097 | [Chart drawing dock](done/0097-chart-drawing-dock.md) | done |
| 0098 | [CandlestickChart controller refactor (imperative chart core)](done/0098-chart-controller-refactor.md) | done |
| 0099 | [DeFi LP out-of-range monitor + notification (+ advisory rebalance hook)](done/0099-defi-position-out-of-range-monitor.md) | done |
| 0100 | [Watchlist condition scanners](done/0100-watchlist-condition-scanners.md) | done |
| 0101 | [Composite quality/momentum screening rank](done/0101-composite-quality-rank.md) | done |
| 0102 | [Crypto sector rotation](done/0102-crypto-sector-rotation.md) | done |
| 0103 | [Reddit crowd sentiment source](done/0103-reddit-crowd-sentiment.md) | done |
| 0104 | [Drawing read-back + position & range tools](done/0104-drawing-readback-and-position-tools.md) | done |
| 0105 | [Chart legibility (per-pane labels, level colours/labels, primitive tooltips, glossary completeness, zoom-clip)](done/0105-chart-legibility.md) | done |
| 0106 | [Remove agent mode (always-on gesture forwarding)](done/0106-remove-agent-mode.md) | done |
| 0107 | [DeFi token & protocol fundamentals](done/0107-defi-fundamentals.md) | done |
| 0108 | [X / social sentiment source](done/0108-social-sentiment-source.md) | done |
| 0109 | [MCP tool consolidation (same-verb clusters → discriminated tools)](done/0109-mcp-tool-consolidation.md) | done |
| 0110 | [Watch management UX: condition display, delete, and notes](done/0110-watch-management-ux.md) | done |
| 0111 | [Reddit OAuth access path](done/0111-reddit-oauth-access-path.md) | won't do |
| 0112 | [Living behavioral-spec layer (`docs/architecture/specs/`)](done/0112-living-behavioral-specs.md) | done |
| 0113 | [Event / economic calendar data source](done/0113-event-calendar-source.md) | done |
| 0114 | [Fusion gate doc conformance: bring the advisor's documented contract back to ADR-0071](done/0114-fusion-gate-doc-conformance.md) | done |
| 0115 | [Roll ADR-0108's owner-skill vocabulary out across all five enumeration sites](done/0115-owner-vocabulary-rollout.md) | done |
| 0116 | [In-house TradingView scan payload (drop `tradingview-screener`)](done/0116-in-house-tradingview-scan-payload.md) | done |
| 0117 | [Market-aware screener profiles (fix empty crypto/forex screens)](done/0117-market-aware-screener-profiles.md) | won't do |
