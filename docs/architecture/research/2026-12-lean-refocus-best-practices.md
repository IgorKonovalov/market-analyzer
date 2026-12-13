# Research notes — best practices for a discretionary crypto chart-analysis + position-risk cockpit (2026-12-13)

Supporting [Plan 0118](../plans/done/0118-lean-refocus-prune.md) and [Plan 0119](../plans/0119-classical-charting-methodology.md). Web research; primary sources (exchange documentation, library documentation, papers) preferred; practitioner material flagged.

## 1. Position risk

- **Fixed-fractional risk with R as the unit.** Size = cash at risk ÷ (entry − stop). Professional range 0.5–2 % of equity per trade. [Van Tharp, R and R-multiples](https://vantharp.com/wp-content/uploads/2018/06/A_Short_Lesson_on_R_and_R-multiple.pdf).
- **Optimal f is an upper bound, never a target** — it implies a drawdown at least as large as f. [Vince, Mathematics of Money Management](https://archive.org/download/mathematics_202103/Mathematics%20Of%20Money%20Management.%20Ralph%20Vince.pdf).
- **Invalidation first, stop second, size last.** Invalidation is the structural price where the thesis is wrong; the stop sits slightly beyond it (structure ± k·ATR, or close-only); size is derived so the stop costs the risk budget. Never move the stop to make a size affordable.
- **ATR / Chandelier trailing** (highest high since entry − 3·ATR(22)) is ratchet-only, activates after ~1R, is evaluated on bar close, and degrades in chop (ADX < 20). Practitioner evidence only.
- **Scaling out** raises win rate and shrinks average win; compare on total R. A common compromise: part at 1.5–2R, trail the rest.
- **Liquidation, Binance USDS-M:** LP = (WB − TMM1 + UPNL1 + cum − Side·Pos·EP) ÷ (Pos·MMR − Side·Pos); isolated: TMM1 = UPNL1 = 0 and WB = isolated balance; tiered MMR by notional; mark-price driven. [Binance FAQ](https://www.binance.com/en/support/faq/b3c689c1f50a44cabb3a84e663b81d93).
- **Liquidation, Bybit UTA isolated:** long LP = [EP·Size − EP·Size/L − ExtraMargin/(1 − takerFee) − MMDeduction] ÷ [Size − Size·MMR]. [Bybit](https://www.bybit.kz/en-KAZ/help-center/article/Liquidation-Price-Calculation-under-Isolated-Mode-Unified-Trading-Account). Cross-margin liquidation depends on the whole wallet — a per-position line is exact only in isolated mode.
- **Funding as carry:** notional × rate every 8 h; 0.01 %/8 h ≈ 10.95 % APR on notional; leverage multiplies drag on equity. [Elm Wealth primer](https://elmwealth.com/perpetual-futures/).

## 2. Multi-timeframe analysis, structure, and how to state certainty

- **Three timeframes, strict top-down.** HTF = bias and levels; MTF = structure; LTF = trigger and stop. Write the HTF read down before descending; LTF never overrules HTF. For 4h–1w work: 1w → 1d → 4h.
- **Swing pivots are deterministic but lagging.** A pivot with N bars each side is only known N bars later; labelling it on the pivot bar is lookahead. The signal layer timestamps structure breaks at the confirmation bar.
- **SMC / ICT concepts (order blocks, FVGs) have no credible evidence of edge** in mechanical, lookahead-free tests; FVG fill rates equal the random-level base rate. Only stop-clustering beyond prior highs/lows has academic support (Osler 2003/2005). Keep them off by default and never as scored evidence. [IndicatorEdge](https://indicatoredge.io/smart-money), [StatOasis](https://statoasis.com/overfit/research/ict-backtest-what-survives).
- **Checklists beat conviction numbers.** Journal studies show self-rated conviction tracks confirmation bias, not outcomes. Binary pre-trade checklist; size fixed by rule and decoupled from conviction; process score separate from outcome.
- **If a probability is ever emitted, score it** (Brier: calibration + resolution). [Schoemaker & Tetlock, HBR 2016](https://www.crforum.co.uk/wp-content/uploads/2016/10/2016_Schoemaker_Tetlock_Superforecasting-HBR-May-2016.pdf).
- **Automate:** confirmed pivots, HH/HL/LH/LL state, confirmed breaks, ATR, distance to levels, R math, liquidation, carry. **Leave to judgment:** whether a level matters, regime in chop, cross-timeframe interaction, the final verdict.

## 3. Agent-driven analysis tools

- **Few, task-shaped, non-overlapping tools; structured high-signal responses; actionable errors.** [Anthropic, Writing effective tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents).
- **Facts object pattern:** code computes, model narrates; facts carry provenance (`source`, `as_of`, bar close); the model is told to introduce no new numbers.
- **Latency:** multi-agent trading pipelines add minutes; bind indicator calculators so outputs are numerically verifiable; cache features; no training in the request path. [QuantAgent](https://arxiv.org/html/2509.09995v3), [Trading Agents or Market Crashers](https://arxiv.org/pdf/2609.19705).
- **Portfolio state lives in a structured store queried by tools**, never in model memory (agents hallucinated already-closed positions). An external risk layer that clips unsupported intentions is what made results safer. [TradeTrap](https://arxiv.org/pdf/2512.02261).
- **Vision models on charts:** usable for gestalt, unreliable for numbers (41 % wrong trend descriptions in one line-chart study). **Screenshot number extraction** fails by dropped decimals, digit substitutions, neighbouring-row reads, and hallucinated values. Mitigate with arithmetic cross-checks (size × price = notional; implied liquidation vs displayed), echo-back confirmation, typed input as primary. [arXiv 2406.00257](https://arxiv.org/pdf/2406.00257), [arXiv 2611.22252](https://arxiv.org/pdf/2611.22252).

## 4. Crypto context signals, 4h–1w horizon — evidence ranking

| Tier | Signal | Evidence | Use |
|---|---|---|---|
| 1 | Funding / basis extremes | High positive carry predicts large drops and liquidations; carry is driven by leveraged trend-chasing demand. [BIS WP 1087](https://www.bis.org/publications/working-paper-1087-crypto-carry.pdf) | Asymmetric downside-risk flag for longs; does not time entries |
| 1 | Open-interest change with price | Linked to volatility and fragility, not direction. [arXiv 2402.03953](https://arxiv.org/pdf/2402.03953) | Cascade-risk context only |
| 2 | MVRV / realised price | Historical extremes informative; Z-score non-stationary; walk-forward filters underperform buy-and-hold | Weekly cycle badge, BTC/ETH only |
| 3 | Polymarket prices | Well calibrated in aggregate; worse in thin markets and for longshots. [Princeton thesis](https://theses-dissertations.princeton.edu/entities/publication/d5708372-5ea3-4252-b669-7f9cee07387c) | Volume-filtered external reference |
| 4 | Liquidation heatmaps, long/short ratios | Vendor-modelled, no published backtests | Labelled "modelled estimate", off by default |
| 4 | Fear & Greed | Returns drive the index; it does not Granger-cause returns. [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S305070062600006X) | Descriptive only |
| 4 | Stablecoin dominance | Largely the inverse BTC chart by construction | Skip |

## 5. Chart UX

- **Default chart:** candles, volume, horizontal levels, swing-structure markers, at most one MA pair, one optional oscillator pane. Clutter test: trend, levels, entry criteria and risk placement visible at a glance.
- **Position rendering (TradingView conventions):** entry line; stop line with `−1R` axis label; dashed target lines in R; translucent risk/reward rectangles from entry time only; dotted liquidation line (isolated mode only); alert lines as thin dashed price lines.
- **lightweight-charts v5:** `createPriceLine` with axis labels for all level lines; series primitives (`paneViews`, `priceAxisViews`, `autoscaleInfo`) for R zones; `IPaneApi.setVisible()` (5.4) for hideable oscillator panes; official plugin examples to start from: Partial Price Line, Rectangle Drawing Tool, User Price Alerts. [Primitives](https://tradingview.github.io/lightweight-charts/docs/plugins/series-primitives), [Release notes](https://tradingview.github.io/lightweight-charts/docs/release-notes).

## 6. Alerting

- **Edge-triggered with hysteresis and cooldown** (re-arm after ~0.5 % or k·ATR retreat); naive level checks spam every poll.
- **Fingerprint dedup** (`kind, symbol, level, direction`) with digest counts ("level tested 3×" is itself information); one relay; severity tiers; quiet hours.
- **Persist last state** so restarts neither duplicate nor lose alerts; bounded retries.
- **Electron on Linux:** `Notification` via libnotify; `urgency: critical` honoured; check `Notification.isSupported()`. [Electron docs](https://www.electronjs.org/docs/latest/api/notification).
- **Worth having:** user-level cross (tick, hysteresis); confirmed structure break (bar close, confirmed pivots); distance to stop / liquidation (tick, critical); funding extreme (percentile); OI surge with price move; trailing-stop ratchet moved (informational).

## Implications adopted in Plans 0118 / 0119

1. Deterministic facts layer replaces the Sharpe/ML gate; no training in the request path; everything computed from closed bars and cached.
2. R is the unit everywhere; conviction never scales size.
3. `invalidation`, `stop` and `stop_rule` are separate fields on a position.
4. Exchange-exact liquidation per venue and margin mode; liquidation line only for isolated positions.
5. Confirmed pivots only, timestamped at confirmation; SMC overlays off by default and never scored.
6. Checklist verdicts (`plan` / `watch` / `no_trade`), no numeric conviction, no unscored probabilities.
7. Context signals carry an `evidence_tier`; tier 1 shown by default, tier 4 descriptive.
8. Screenshot intake = extraction + sidecar consistency recompute + echo-back.
9. Small tool surface shaped by the owner's questions, with provenance fields.
10. Chart defaults and position rendering per §5.
11. Alert engine in the sidecar with hysteresis, dedup, persisted state and severity tiers.
12. Determinism and no-lookahead carried over from the previous design.
