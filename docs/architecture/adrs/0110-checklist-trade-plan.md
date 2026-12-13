# ADR-0110 — Checklist trade plan replaces fused conviction

> **Status:** proposed
> **Date:** 2026-12-13
> **Related plan(s):** [0119 — classical-charting methodology](../plans/0119-classical-charting-methodology.md)

## Context

The advisor `recommend` that ADR-0068, 0071 and 0075 governed fused a strategy vote, a walk-forward Sharpe sign and a one-bar ML forecast into a conviction scalar. The inputs disagreed most of the time, so the answer was grey. It took minutes and never read levels or the owner's position. ADR-0109 superseded those ADRs, and Plan 0118 deleted the code. Nothing has replaced it yet. The agent has facts and risk arithmetic but no repeatable rule that turns them into a trade frame.

The owner trades a discretionary classical-charting method, the reference curriculum, which Plan 0119 read into a private digest and the owner reviewed item by item (2026-12-13). The method is a checklist: trend first, a key horizontal level, confirmation by close, the stop where the thesis is invalidated, a measured or structural target, and a minimum reward to risk. It names no probabilities. Its thresholds are defaults the trader may tune, not laws. Two of them were checked against the source stills: the 3:1 gate and stop-at-invalidation.

The open choice is how the sidecar expresses that method. It could expose a single score, gate on every check, emit a probability, or answer with a checklist and a rule-derived verdict. It also has to decide whether an open position gets a deterministic action or only facts.

## Decision

We add a `trade_plan` MCP tool and a `plan_checks` block on `position_risk`, both built on one `advisor/checklist.py`. The tool returns a ten-item checklist. Each item is `pass`, `fail`, `pending` (item 3 only) or `n.a.`, and carries the rule that fired, the value it used and the source bar timestamp. A verdict of `plan`, `watch` or `no_trade` is derived **from items 1, 3, 6, 7 and 8 only**. There is no conviction scalar and no probability. Every threshold below is one fixed default, from the reference curriculum unless marked otherwise.

| # | Item | Rule (default) |
|---|---|---|
| 1 | HTF bias agrees with the side | HTF is one step up (1d→1w, 4h→1d). A long is opposed when the HTF close is below a falling SMA 200 or the HTF is in stage 4; a short mirrors this (above a rising SMA 200, or stage 2). Neutral passes. Slope is the sign of the change over 20 bars, flat if it is under 1% per 10 bars. Stage uses SMA 30 on 1w and SMA 210 on 1d. The 50 SMA tier is reported. |
| 2 | Key horizontal level | ≥ 2 separate tests (≥ 10 bars apart, with ≥ 3× ATR(14) excursion between them), or a polarity flip. The zone is ±1% of price, or the touch span if wider. Reported. |
| 3 | Confirmation | `pass`: at least one close beyond the zone edge on the working timeframe; a wick never counts. Also reported: 2 consecutive closes, a 3% close beyond, and breakout-bar volume ≥ 1.5× the prior-20-bar mean, with which of them fired. `pending`: no close beyond yet. `fail`: a close beyond, then a close back inside the zone. |
| 4 | Two-level filter | The horizontal or lower-high / higher-low break followed the trendline break (pivots 2 bars each side on closes). `n.a.` without a trendline break. Reported. |
| 5 | Retest | A throwback or pullback held, failed or is pending. Reported. |
| 6 | Stop = invalidation | The stop sits beyond the key level's far zone edge, and the tool places it 1% beyond that edge. A candle entry uses the trigger candle's extreme + 1%. A false break uses the recaptured level + 1%, with the sweep extreme + 1% as a wider candidate. A money, percent or MA stop never passes. |
| 7 | First target | The measured move (1× pattern height or flagpole, log scale), capped by the first qualifying level between entry and the projection; the uncapped move becomes the second target. With no overhead level: the 1.618 extension. Candle-signal setups use the middle Bollinger band. `fail` if no target can be computed. |
| 8 | Reward to risk | `|T1 − entry| / |entry − stop|`, where entry is the last closed bar's close. R:R at a retest of the zone edge is reported. Gate 3 (the curriculum's, verified); watch band 2 ≤ R:R < 3 (**this project's addition**). |
| 9 | Context risk | Funding beyond its own trailing 90th / 10th percentile against the side; OI rising with price into the entry. Reported. |
| 10 | Candlestick context | No opposing reversal candle at the level in the last 5 bars. Reported. |

**Verdict.** `no_trade` if item 1, 3, 6 or 7 is `fail`, or R:R < 2. `plan` if items 1, 3, 6 and 7 all `pass` and R:R ≥ 3. Otherwise `watch`: the R:R is in the band, item 3 is `pending`, or a verdict item is `n.a.` for lack of data. `trade_plan` without `side` evaluates long and short and returns both checklists, each with its own verdict.

**Open positions.** `position_risk.plan_checks` evaluates the same items against the held position, on the position's timeframe. It returns a deterministic `action`, checked in the order below; every fired cue is reported:

- `exit`: the last closed bar closed beyond the position's invalidation level (the owner's, else the structural one `position_risk` derives), or the stop is breached.
- `trim`: no exit, and at least one cue fired since entry: T1 reached; the first test of the 8 EMA; an opposing reversal candle, upthrust or spring at a level in the last 5 bars; the first close through the 50 SMA against the side; item 1 now `fail`.
- `hold`: otherwise.

The break-even cue and the 3-bar failed-reaction window are reported and do not drive `action`. Which stop to use stays the agent's call from `stop_candidates`.

Both outputs carry the ADR-0029 advisory label and never act. If any output ever emits a probability, that output must be logged and Brier-scored against realised outcomes before it ships.

## Consequences

### Positive
- Same bars, same verdict and same action: the owner audits a rule and the value it fired at, not a number.
- A forming setup (`pending` → `watch`) is distinguishable from a bad one (`no_trade`), and `watch` maps directly to an alert at the trigger.
- The open-position ask ("hold or exit?") gets a repeatable answer whose cause is named.

### Negative
- The thresholds are defaults the curriculum leaves to taste, and most are `qualitative` or `unverified`. A verdict can flip on a 1% buffer or a 2-vs-3 R:R boundary. The checklist shows the value but does not soften the edge.
- The verdict ignores the context items (2, 4, 5, 9, 10) by design. A `plan` with extreme funding against it is still a `plan`; the agent has to read the reported items.
- Entry at the last close understates R:R for traders who wait for the retest; the retest R:R is reported, not used.
- Without a backtest engine (ADR-0109), the verdict and the trim cues are not scored against outcomes. A verdict journal is a followup.
- The management `action` is a second rule set to review. Its trim cues come from walkthrough practice, not stated rules.

## Alternatives considered

### Alternative A — Weighted score over the ten items
Sum the items into a 0–100 conviction. Rejected: this is the fused-conviction shape ADR-0109 removed. It turns qualitative defaults into false precision, and it hides which rule failed.

### Alternative B — Every item gates the verdict
Any failing item means `no_trade`. Rejected: the curriculum treats funding, candles, retests and the two-level filter as cautions, not gates. Gating on all ten would make `no_trade` the near-constant answer and teach the owner to ignore it.

### Alternative C — A probability of success
Emit P(target before stop). Rejected: there is no calibration data and no engine to produce any, and the project forbids probabilities in payloads. The Brier clause above is the price of ever reversing this.

### Alternative D — Facts only, no verdict
Return the checks and let the agent decide, for new trades and open positions alike. Rejected by the owner (2026-12-13) for both: an unlabelled chat judgment is unrepeatable, which is ADR-0029's original argument for a first-class advisory output.

## Notes

Threshold provenance and the owner's phase 3 decisions live in the private digest (`parameters.md`, `conflicts.md`). This repository cites them only as "the reference curriculum". Research basis: [2026-12 lean refocus](../research/2026-12-lean-refocus-best-practices.md) §2.
