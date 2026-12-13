# Roadmap — market-analyser

> **Status:** living document, aspirational; not a plan. Plans commit, ADRs decide. Last refreshed 2026-12-13 at the lean refocus ([ADR-0109](adrs/0109-lean-refocus-crypto-chart-analysis.md)). The pre-refocus roadmap (shipped-vs-planned ledger, five pillars, DeFi and execution tiers) is in git history before this commit.

## What the app is for

One owner, one question, asked from Claude Code and answered on a live chart: *given this crypto chart and this position, where is the thesis wrong, what is the risk in R, and what is the next target.* The analysis follows one classical-charting curriculum — trend first, a key horizontal level, confirmation before action, stop at invalidation, measured targets, a minimum reward-to-risk, higher timeframe sets bias — held as a local knowledge base in the private skills repository.

## Target shape

| Layer | Target |
|-------|--------|
| Markets | Crypto spot and perpetuals. BTC/USDT primary; ETH, AAVE, UNI, AERO. Binance → Coinbase → typed error. |
| Timeframes | 1w, 1d, 4h as the working ladder; 1h rarely. |
| Facts (sidecar, deterministic, cached) | `analyze_symbol`, `multi_timeframe_analysis`, levels, structure, chart and candle patterns with confirmation state, divergences, volume, squeeze, stages, ATR and vol state; context reads (funding, OI, MVRV, Fear & Greed, Polymarket) with an evidence tier. |
| Positions and risk | A persisted `positions` store (typed or screenshot intake with consistency recompute). `position_risk`: 1R, current R, invalidation and stop from structure, size for the risk budget, exchange-exact isolated liquidation (Binance USDS-M, Bybit UTA), funding carry, next structural targets with R:R. |
| Trade frame | `trade_plan`: the curriculum's checklist, each item pass / fail / n.a. with the measured fact; verdict `plan` / `watch` / `no_trade`; no probabilities, no conviction scalar (ADR-0110). Same checks re-evaluated on open positions to frame hold / trim / exit. |
| Chart | Clean by default: candles, volume, levels, swing markers, one optional MA pair, one hideable oscillator pane. Positions drawn: entry, `−1R` stop, targets in R, risk/reward boxes, liquidation (isolated only). Every drawable card concept has an `annotate_chart` kind. |
| Alerts | Level cross, confirmed structure break, distance to stop or liquidation, funding extreme; hysteresis, dedup, persisted state; OS notification for critical. |
| Harness | Three skills: `chart-analyst`, `architect`, `dev`. One-page CLAUDE.md. Two deny hooks for commit hygiene. |
| Boundary | Advisory only (ADR-0029). No orders, no trade keys, no execution. |

## After Plans 0118 and 0119

Candidates, not commitments:

- **Verdict journal.** Persist each `trade_plan` verdict and score it against the next N closed bars — process score against outcome, without reviving the backtest engine.
- **Read-only positions import** from Binance USDS-M using the surviving read keys, replacing typed and screenshot intake for that venue.
- **Telegram relay** for critical alerts when the desktop is closed.
- **Knowledge-base refresh loop:** re-pull new lessons from the curriculum sources and route them to cards.
- **4h rules** for stages and measured moves once the 1d / 1w rules have been used for a while.

## Not on the roadmap

Trade execution, DeFi accounting, TradFi markets, ML forecasting, backtesting as a product, multi-user or hosted deployment. Each was considered and either superseded (ADR-0109) or never taken (ADR-0025).
