# ADR-0109 — Lean refocus on crypto chart analysis and position risk

> **Status:** accepted (2026-12-13, owner decision; Plan 0118 phase 0)
> **Date:** 2026-12-13
> **Related plan(s):** [0118 — Lean refocus, part 1: prune](../plans/done/0118-lean-refocus-prune.md), [0119 — Lean refocus, part 2: classical-charting methodology](../plans/0119-classical-charting-methodology.md)
> **Supersedes:** the 50 ADRs in the table below

## Context

Seven months of growth produced 108 ADRs, 112 closed plans, 59 MCP tools, 14 desktop views, nine skills, ~54k lines of Python and ~54k of TypeScript. The owner uses one path: deep crypto chart analysis and position-risk advice, driven from Claude Code and shown on the live chart. The other four products the repository grew (TradFi screener, DeFi accounting, backtester, ML forecaster) are unused.

The used path is also the worst-served. `recommend` fuses one strategy's live vote with the sign of a five-fold walk-forward Sharpe (std ≈ 1.2 against a mean ≈ 0.2) and a one-bar ML direction forecast into a conviction scalar. Those inputs disagree most of the time, so the answer is grey. The condition snapshot — levels, structure, patterns — never votes, and the owner's actual position is not an input. Each call trains ~15 gradient-boosting models and runs ~5,500 one-row SQL lookups with no cache, so it takes minutes. Both complaints are structural, not tuning problems ([research note](../research/2026-12-lean-refocus-best-practices.md)).

The owner's method is discretionary classical charting: trend first, a key horizontal level, confirmation before action, the stop where the thesis is invalidated, measured targets, a minimum reward-to-risk, higher timeframe sets bias. That is a checklist an agent can execute faithfully from deterministic facts. It is not a probability, and it was never what the fusion engine computed.

Orientation cost had also become real: a 38k-word plans index, a close ceremony with living-spec reconciliation, generated API reference and version bumps, and a skill ecosystem where the wrong skill answering was a routine failure.

## Decision

We refocus `market-analyser` on one product: **crypto chart analysis and position risk, from Claude Code, drawn on a clean live chart.** Plan 0118 prunes in place and Plan 0119 encodes the method.

- **Keep:** crypto OHLCV (Binance → Coinbase → typed error), the deterministic `analysis/` layer, crypto context reads (funding, open interest, MVRV, Fear & Greed, Polymarket) each labelled with an evidence tier, the Electron chart viewer with user drawings, alerts with OS notifications, the SSE event stream, and the MCP control surface (ADR-0015).
- **Add:** a persisted `positions` store and a `position_risk` tool (R math, structural invalidation and stop, exchange-exact isolated-mode liquidation for Binance USDS-M and Bybit UTA, funding carry, size for the risk budget), four alert kinds, and — in 0119 — detectors plus a checklist-shaped `trade_plan` whose verdict is `plan` / `watch` / `no_trade` with no conviction scalar.
- **Delete:** DeFi, TradFi, backtesting and strategies, ML forecasting, the fusion engine and its track record, news and social sentiment, the screener and sector taxonomy, the generated API reference, the living-spec layer, i18n, glossary, chart presets and style store, eleven desktop views, and trade execution as a direction.
- **Process:** three skills (`chart-analyst`, lean `architect`, lean `dev`); commit hygiene as a CLAUDE.md section enforced by two deny hooks instead of a skill; the plan-phase owner vocabulary becomes `architect`, `dev`, `skill-creator`, `human`; the close ceremony is a status flip, a `git mv` and one index line. No per-plan version bump; releases are tagged when the owner wants one.
- **Archive, never rewrite:** git history, closed plans and superseded ADRs stay as the record. The 85 MB bar cache survives.

The advisory boundary (ADR-0029) still holds: `position_risk` and `trade_plan` may recommend, labelled, and never act. Determinism and no-lookahead (ADR-0018's spirit, ADR-0048's confirmed pivots) carry over unchanged.

## Consequences

### Positive
- One product, one question answered fast: a chart read and a risk frame from cached bars in about a second, with the owner's position as an input.
- Certainty expressed as checklist items the owner can audit, each carrying the fact and bar timestamp that justified it, instead of a scalar nobody could trust.
- Roughly 60% less code and 70% fewer tools to orient in; the agent routes to one analysis skill without asking.
- The chart becomes the output surface: structure, invalidation, stop, targets and liquidation are drawn, not narrated.

### Negative
- Capabilities that worked are deleted: DeFi P&L replay, the TradFi screener, the backtester. Reviving any of them means a new plan against the archived ADRs, not an undo.
- No historical validation of the method: the checklist's rules are the curriculum's, not measured. A later plan may score verdicts against outcomes without reviving the engine (0119 followups).
- The one-page CLAUDE.md and lean skills drop guard-rails that caught real drift (spec reconciliation, generated reference). The owner accepts this for a single-user repository.
- Between 0118 phase 0b and the end of phase 1, deleted capabilities have no skill but still have tools; the agent must say "removed" rather than improvise.

### Neutral
- The repository stays public; the method's source is referenced only from the private skills repository.
- `binance_read_api_key` / `binance_read_api_secret` survive solely to fetch leverage-bracket tables; every other secret key is removed.

## Alternatives considered

### Alternative A — Keep everything, fix `recommend`
Cache the models, add the snapshot as a voter, pass the position in. Rejected: the grey output comes from fusing weak, disagreeing signals, not from a missing cache; and the unused 80% of the repository would keep taxing every session's orientation and every dependency bump.

### Alternative B — Start a new repository
A clean `crypto-chart-analyst` repo, copying the data and analysis layers. Rejected: the kept core (data adapters, `analysis/`, chart viewer, alerts, SSE, MCP mount) is most of the surviving value and is already tested here; a new repo loses history, the bar cache and the ADR record for no structural gain.

### Alternative C — Prune, but keep backtesting to validate the method
Rejected for now: the method is discretionary and the owner wants it applied, not scored, first. A verdict journal (persist `trade_plan` verdicts, score against later bars) gives the validation signal later without the engine, strategies, or walk-forward machinery.

## Superseded ADRs

Each file below carries `superseded by ADR-0109` in its status line; its prior status is preserved in parentheses there. The decisions stand as history and are not reversed retroactively; the code they governed is removed by Plan 0118.

| ADR | Title | Group |
|-----|-------|-------|
| [0025](0025-trade-execution-feasibility.md) | Trade-execution feasibility: posture, guardrails, and venue comparison | Trade execution (never built; ADR-0025 stays untaken) |
| [0043](0043-execution-venue-protocol.md) | ExecutionVenue Protocol + persisted order/position state machine | Trade execution (never built; ADR-0025 stays untaken) |
| [0044](0044-trade-secret-store.md) | Segregated trade-secret store: OS keychain via keyring | Trade execution (never built; ADR-0025 stays untaken) |
| [0072](0072-bounded-autonomy-and-prediction-market-execution.md) | Bounded-autonomy execution for atomic arbitrage, and Polymarket as an execution venue | Trade execution (never built; ADR-0025 stays untaken) |
| [0073](0073-execution-engine-topology-control-plane-data-plane.md) | Execution engine topology: the desktop app is the control plane, not the execution host | Trade execution (never built; ADR-0025 stays untaken) |
| [0074](0074-edge-selection-criteria-for-execution.md) | Edge-selection criteria for execution: where we hunt, and where we refuse to | Trade execution (never built; ADR-0025 stays untaken) |
| [0034](0034-defi-portfolio-aggregator.md) | DeFi portfolio aggregator: Zerion for discovery + tx history, behind a swappable source seam | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0035](0035-defi-domain-placement.md) | DeFi domain placement: a `defi/` package, on-chain fetch as ADR-0031 sources | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0036](0036-defi-pnl-reconstruction.md) | DeFi P&L by transaction replay: event taxonomy, block-time pricing, average-cost lots | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0037](0037-defi-position-risk-forecast.md) | DeFi position risk & forecast: conditional facts, not market prediction | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0042](0042-cross-venue-portfolio-aggregation.md) | Cross-venue portfolio aggregation: one read-only view, average-cost basis | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0079](0079-defi-pnl-gauge-swaps-unclaimed.md) | DeFi P&L completeness: gauge-event resolution, swap booking, and a bounded unclaimed-reward augmentation | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0080](0080-executable-quote-pricing-concentrated-liquidity.md) | Executable-quote pricing via on-chain Quoters; unify constant-product + concentrated liquidity behind one read-only source | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0081](0081-defi-pnl-wallet-total-gap.md) | Closing the DeFi P&L wallet-total gap: Alchemy historical-price fallback + bare-transfer custody-move classification | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0082](0082-defi-pnl-partial-totals-and-windowed-lp-profitability.md) | DeFi P&L: partial wallet totals + per-LP time-windowed profitability | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0085](0085-defi-pnl-user-attested-dust-tokens.md) | DeFi P&L: user-attested dust-token zero-value override | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0086](0086-cl-quoter-revert-omit-taxonomy.md) | Concentrated-liquidity Quoter reverts: omit the pool on a quote-leg revert, raise on structural-read / decode failure | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0093](0093-defi-position-monitor-dwell-triggered.md) | DeFi LP position monitoring runs as a dedicated dwell-triggered scheduler | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0102](0102-defi-token-fundamentals-source.md) | DeFi token & protocol fundamentals as a data source | DeFi (portfolio, P&L replay, LP monitor, fundamentals, quoter pricing) |
| [0098](0098-reddit-keyless-crowd-sentiment.md) | Reddit as a keyless crowd-sentiment source | News, social sentiment, event calendar |
| [0103](0103-social-x-sentiment-source.md) | X (Twitter) / social sentiment as a keyed source | News, social sentiment, event calendar |
| [0105](0105-reddit-keyed-oauth-access-path.md) | Reddit keyed OAuth access path | News, social sentiment, event calendar |
| [0107](0107-event-calendar-composed-source.md) | Event / economic calendar as a composed, keyless-first data source | News, social sentiment, event calendar |
| [0033](0033-empty-ohlcv-response-by-recency.md) | Empty Yahoo OHLCV response classified by window recency | TradFi screener, quality rank, sector taxonomy, Yahoo |
| [0095](0095-watchlist-scan-fanout-harness.md) | Shared watchlist-scan fan-out harness | TradFi screener, quality rank, sector taxonomy, Yahoo |
| [0096](0096-screening-quality-rank-conditions-side.md) | Screening quality rank stays on the conditions side of ADR-0029 | TradFi screener, quality rank, sector taxonomy, Yahoo |
| [0097](0097-crypto-sector-taxonomy-and-baskets.md) | Crypto sector taxonomy and representative baskets | TradFi screener, quality rank, sector taxonomy, Yahoo |
| [0004](0004-strategy-interface.md) | Strategy interface: typed function + declarative params | Backtesting and strategies |
| [0018](0018-backtest-result-schema.md) | BacktestResult schema | Backtesting and strategies |
| [0024](0024-extended-backtest-metrics.md) | Extended backtest metrics: definitions and degenerate-value convention | Backtesting and strategies |
| [0050](0050-short-selling-strategy-backtest.md) | Short-selling in the strategy + backtest contract | Backtesting and strategies |
| [0030](0030-forecasting-subsystem.md) | Forecasting subsystem: causal, validated, direction-as-probability | ML forecasting (direction, volatility, regime, explainability) |
| [0040](0040-forecasting-model-artifacts.md) | Forecasting model artifacts: deterministic library stack + versioning & provenance | ML forecasting (direction, volatility, regime, explainability) |
| [0054](0054-exogenous-forecast-features-multi-horizon.md) | Exogenous forecast features join lag-1 as-of; horizons validate independently | ML forecasting (direction, volatility, regime, explainability) |
| [0057](0057-forecast-feature-set-tiers.md) | Forecast feature sets tier by historical depth; the richest eligible tier trains | ML forecasting (direction, volatility, regime, explainability) |
| [0058](0058-forecast-recommendation-explainability.md) | Forecast & recommendation explainability contract | ML forecasting (direction, volatility, regime, explainability) |
| [0070](0070-non-directional-forecast-targets.md) | Non-directional forecast targets: volatility + regime-transition as distinct forecast kinds | ML forecasting (direction, volatility, regime, explainability) |
| [0071](0071-advisor-non-directional-inputs-and-direction-demotion.md) | Advisor consumes non-directional forecasts as non-voting inputs; direction leg demoted to non-gating | ML forecasting (direction, volatility, regime, explainability) |
| [0068](0068-technical-read-advisory-tier.md) | Technical-read tier: a second, lesser sanctioned conditions→decision crossing | Advisory fusion and its track record |
| [0075](0075-recommendation-outcome-attribution.md) | Recommendation outcome attribution: how we score the advisor's live track record | Advisory fusion and its track record |
| [0060](0060-glossary-tooltip-interaction-posture.md) | Glossary tooltips: a scoped exception to the advisory panels' no-interactive-element posture | UI layers removed (glossary, style store, i18n, user overlay form, presets) |
| [0062](0062-user-chart-style-overrides.md) | User chart-style overrides: a unified typed style store over the theme tokens | UI layers removed (glossary, style store, i18n, user overlay form, presets) |
| [0063](0063-in-house-i18n-and-reason-codes.md) | In-house renderer-side i18n via typed catalogs + structured sidecar reason-codes | UI layers removed (glossary, style store, i18n, user overlay form, presets) |
| [0077](0077-user-originated-display-overlays.md) | User-originated display overlays (renderer-owned indicator layer) | UI layers removed (glossary, style store, i18n, user overlay form, presets) |
| [0089](0089-chart-display-presets.md) | Chart display presets (renderer-owned layer-composition container) | UI layers removed (glossary, style store, i18n, user overlay form, presets) |
| [0064](0064-generated-sidecar-api-reference.md) | Generated sidecar API reference from live introspection, CI-gated | Process machinery removed (generated API reference, per-plan version bump, living specs, seven-value owner vocabulary) |
| [0087](0087-versioning-and-release-cadence.md) | Application versioning: SemVer 0.x with `major_version_zero`, commitizen as the single bump authority run at plan close | Process machinery removed (generated API reference, per-plan version bump, living specs, seven-value owner vocabulary) |
| [0106](0106-spec-system-posture-and-living-specs.md) | Documentation-system posture: keep bespoke plans + ADRs, add a native living-spec layer, decline OpenSpec for the core repo | Process machinery removed (generated API reference, per-plan version bump, living specs, seven-value owner vocabulary) |
| [0108](0108-owner-skill-vocabulary-includes-doc-owners.md) | The plan-phase owner-skill vocabulary includes `architect` and `skill-creator` | Process machinery removed (generated API reference, per-plan version bump, living specs, seven-value owner vocabulary) |
| [0069](0069-crypto-first-asset-class-positioning.md) | Crypto-first asset-class positioning (TradFi supported, secondary) | Positioning |

ADRs not in this table remain in force. In particular ADR-0029 (advisory boundary), ADR-0015 / 0016 / 0017 (control surface, standalone sidecar, SSE), ADR-0048 / 0084 / 0091 / 0099 (patterns, structure, annotations, drawings), ADR-0052 / 0076 (Binance, Coinbase), ADR-0055 / 0094 (alerts, notifications), ADR-0041 (Polymarket) and ADR-0104 (tool granularity) are the ones Plans 0118 / 0119 build on. ADR-0039 (theming) stays because the Settings view keeps the theme toggle.
