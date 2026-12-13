# 0119 — Lean refocus, part 2: classical-charting methodology (detectors, trade plan, knowledge base)

> **Status:** draft
> **Created:** 2026-12-13
> **Owner skill(s):** architect (phase 0), dev (phases 1–3), skill-creator (phases 4, 6 — in the private skills repo), human (phase 5 review)
> **Depends on:** [0118 — prune](done/0118-lean-refocus-prune.md) (positions store, `position_risk`, `chart-analyst` skill shell, clean chart).
> **Related ADRs:** [0023](../adrs/0023-technical-analysis-surface.md), [0029](../adrs/0029-advisory-recommendation-boundary.md), [0045](../adrs/0045-candlestick-pattern-span-delivery.md), [0048](../adrs/0048-classical-chart-pattern-detection.md), [0084](../adrs/0084-market-structure-as-distinct-trend-read.md), [0099](../adrs/0099-user-drawing-readback-and-advisory-positions.md), ADR-0109 (from 0118). New **ADR-0110 — Checklist trade plan replaces fused conviction** (phase 0).
> **Research basis:** [research/2026-12-lean-refocus-best-practices.md](../research/2026-12-lean-refocus-best-practices.md) §2, §3.

## TL;DR

The owner wants the agent to analyse charts and frame trades **the way a specific classical-charting curriculum teaches it** — the curriculum itself — three video series: a ~500-lesson daily-education series (~30 h), a short trading-wisdom lesson series, and four long-form market walkthroughs, ~527 videos in all — is referenced only from the private skills repository, never from here. The brief is **all** of its available teaching, not a sample. Its method is a discretionary checklist: trend first; a diagonal break only *alerts*, the horizontal or lower-high break *confirms*; confirmation by close, N closes, percent filter or volume; the stop is where the thesis is invalidated at a key horizontal level, never a money stop; targets from the measured move and overhead structure, with polarity; minimum 3:1 reward to risk; higher timeframe sets bias, lower timeframe gives the entry; most reversal patterns fail, so ride trends.

That shape is exactly what an agent can execute and exactly what the deleted fusion engine was not. This plan adds the **deterministic detectors** the method needs, a **`trade_plan` tool that is the checklist itself** (each item pass / fail / n.a. with the measured fact, no conviction scalar), **~25 more candlestick patterns**, and a **knowledge base of concept cards** distilled from the curriculum into the `chart-analyst` skill's references.

## Problem

After 0118 the agent has facts (levels, structure, patterns, derivatives context) and risk arithmetic, but no **method** for turning them into a trade frame. Left to itself it will narrate every pattern as a signal, pick stops by distance rather than by where the thesis breaks, and hedge with probabilities. The owner already follows a specific classical-charting method and wants the agent to apply *that* method, consistently, the same way every time: trend first, confirmation before action, invalidation-based stops, measured targets, a minimum reward-to-risk, and a bias that most reversals fail. Two things are missing: the deterministic measurements the method needs (confirmation state, two-level filter, retest outcome, measured move, stage), and the method itself written down where the skill can load it.

## Target shape after 0119

### MCP tools (27 → 28)

| Tool | Change |
|---|---|
| `analyze_symbol` | Output reshaped to the curriculum's vocabulary: trend (MA stack, structure, stage 1–4), key levels with polarity history and last-test outcome, active chart and candle patterns **with confirmation state and measured-move target**, two-level-filter state, retest state, divergences (regular + hidden), volume read (breakout volume ratio, volume trend in consolidation), squeeze state, ATR and vol state. Still facts only. |
| `detect_chart_patterns` | Gains `confirmation`, `measured_move`, `obstacle` fields. |
| `multi_timeframe_analysis` | Returns an explicit `htf_bias` / `mtf_structure` / `ltf_trigger` triple and whether they agree. |
| **`trade_plan`** (new) | The checklist (below). Takes `symbol`, `timeframe`, optional `side` and optional `position_id`; publishes the plan's levels to the chart. Advisory-labelled (ADR-0029). |
| `position_risk` | Gains `plan_checks`: the same checklist evaluated against an *open* position (thesis still valid? invalidation intact? HTF still agrees?) to frame hold / trim / exit. |

### The checklist (`TradePlan`)

| # | Item | Measured by | Pass rule |
|---|---|---|---|
| 1 | Higher-timeframe bias agrees with the side | `multi_timeframe_analysis` | HTF trend and stage not opposed |
| 2 | Thesis names a key horizontal level | `detect_levels` + polarity | level has ≥ 2 prior tests or a polarity flip |
| 3 | Confirmation | `confirmation.py` | at least one of: close beyond, N closes (default 2), % filter (default 3%), breakout volume ≥ 1.5× 20-bar mean — the plan reports which |
| 4 | Two-level filter (if entry follows a trendline break) | `two_level_filter.py` | horizontal / lower-high (higher-low) break happened, not just the diagonal |
| 5 | Retest status | `retest.py` | throwback / pullback held, or n.a. if no retest yet |
| 6 | Stop = invalidation | `position_risk` | stop sits beyond the key level with the configured buffer; not a money stop |
| 7 | Target from measured move or structure | `measured_move.py`, `detect_levels` | at least one target with an obstacle check |
| 8 | Reward to risk ≥ 3 at the first target | arithmetic | hard gate for `verdict="plan"`; 2–3 → `"watch"`; < 2 → `"no_trade"` |
| 9 | Context risk | `derivatives_snapshot` | funding percentile not extreme against the side; OI not stacking with price into the entry |
| 10 | Candlestick context | `patterns.py` | no fresh opposing reversal candle at the level |

Verdict is one of `plan` / `watch` / `no_trade` and is **derived from items 1, 3, 6, 7, 8 only**; the rest are reported. There is no numeric conviction. Every item carries the fact that justified it and the source bar timestamp.

### Python additions (`analysis/`)

| Module | Rules |
|---|---|
| `confirmation.py` | `close_beyond`, `n_closes_beyond(n)`, `pct_filter(pct)`, `volume_ratio` for a (level, direction) on closed bars. |
| `two_level_filter.py` | State machine: trendline break → `armed`; horizontal or lower-high / higher-low break → `confirmed`; price back inside → `failed`. Over confirmed pivots only. |
| `retest.py` | Throwback (bullish retest from above) and pullback (bearish retest from below) of a broken level; outcome `held` / `failed` / `pending`. Records polarity flips on `Level`. |
| `measured_move.py` | Pattern height projected from the breakout for rectangles, flags, triangles, head-and-shoulders, double tops/bottoms; obstacle = first clustered level inside the projection. |
| `stages.py` | Stage 1–4 from the slope and position of the 30-period MA on 1w (150 on 1d). |
| `bars.py` | Inside bar, double-inside break, outside bar, narrow-range bar, high-and-tight and equilibrium-tightening consolidation. |
| `squeeze.py` | Bollinger band-width percentile; squeeze on / off. |
| `indicators.py` (+) | RSI failure swing, golden / death cross, first test of a MA since a cross. |
| `patterns.py` (+) | Pinbar, high-wave, hikkake, tweezer top / bottom, belt hold, abandoned baby, three inside up / down, inverted hammer, shooting star, dragonfly / gravestone doji, spinning top, long-legged doji, rising / falling three methods, star. |
| `advisor/checklist.py` | `TradePlan`, `PlanCheck`, verdict rule. |

All trailing (no lookahead), pure functions over `Sequence[Bar]`, deterministic. Pivots are confirmed pivots timestamped at the confirmation bar (research §2).

## Phases

### Phase 0 — ADR-0110 — ½ day

- **Owner skill:** architect
- **ADR-0110 — Checklist trade plan replaces fused conviction.** Records: the checklist replaces the ADR-0068/0071/0075 conviction pipeline (already deleted by 0118); the verdict derivation rule (items 1, 3, 6, 7, 8 only; `plan` / `watch` / `no_trade`); no probabilities or conviction scalars are emitted, and if one ever is it must be logged and Brier-scored (research §2); the R:R ≥ 3 gate and its `watch` band; ADR-0029's advisory label still applies to `trade_plan` and `position_risk`.
- Done when: ADR-0110 committed as `proposed`; the checklist table in this plan and the ADR agree item for item.

### Phase 1 — Detectors — 2–3 days

- **Owner skill:** dev
- Implement the `analysis/` modules above with unit tests built from worked examples the curriculum uses (the fixtures are synthetic bars reproducing each example's geometry; no source material is committed).
- Done when: each detector has a golden test; `analyze_symbol` on BTC 1d warm returns in < 1 s.

### Phase 2 — Candlestick catalog — 1 day

- **Owner skill:** dev
- Extend `patterns.py` with the ~25 additional patterns; each with the context rule the curriculum attaches (e.g. an inverted hammer after a decline is a *bearish-leaning* signal until confirmed; a hanging man needs a bearish confirmation close).
- Done when: catalog tests; the code's docstrings carry the context rule per pattern so phase 4 can generate `candlestick-catalog.md` from them.

### Phase 3 — `trade_plan` and `position_risk.plan_checks` — 1–2 days

- **Owner skill:** dev
- `advisor/checklist.py` + MCP tool; `position_risk` gains `plan_checks`; both publish chart annotations (key level, invalidation, stop, targets, measured-move projection).
- Implements ADR-0110 (phase 0) exactly; the ADR flips to `accepted` at close.
- Done when: `trade_plan("BTC-USD","1d","long")` returns in < 2 s warm with every check populated; a `no_trade` fixture (R:R 1.4) and a `plan` fixture (R:R 3.2, confirmed, HTF agrees) pass.

### Phase 4 — Knowledge base: extraction and concept cards — 2 days

- **Owner skill:** skill-creator
- Lives entirely in `~/Work/LLM_Skills/projects/market-analyzer/` (private). Nothing from this phase is committed here.

- `knowledge/sources.yaml` — the curriculum's playlist URLs and metadata. `knowledge/fetch_transcripts.py` — pulls auto-captions only (no video) for every item with a polite delay and writes one cleaned text file per lesson (title, id, duration, URL header). `knowledge/raw/` is gitignored even there (size); cards are committed.
- Transcripts for **every** video in all three series (~527); none skipped. Distillation, theme by theme (candlesticks; chart patterns; confirmation and levels; trend, MAs and stages; volume; oscillators and divergence; accumulation / distribution; the trading-wisdom lessons; the long-form walkthroughs), into **concept cards** under `skills/chart-analyst/references/cards/<slug>.md`: definition, identification rules, confirmation, stop placement, target rule, failure mode, one example, source lesson ids. Target ~60–80 cards, 15–25k words; every lesson maps to at least one card (a `coverage.md` index lists lesson → card so nothing is silently dropped).
- `references/process.md`: the top-down workflow (trend → level → confirmation → stop → target → R:R → size) and one worked example reconstructed from a long-form walkthrough.
- `references/tool-map.md`: which card is backed by which detector / tool field, and which cards are agent-judgment only (accumulation / distribution phases, pattern morphing, "does this level matter").
- `references/chart-map.md`: which card concepts are drawable and how (`annotate_chart` kinds: level, trendline, pattern envelope, measured-move projection, stage label), so every analysis the method produces can be shown on the live chart, not only narrated.
- `candlestick-catalog.md` generated from the phase 2 docstrings.
- Done when: cards, `process.md`, `tool-map.md`, `chart-map.md` and `coverage.md` exist; every lesson appears in `coverage.md`; every card names its source lesson ids; every numeric rule is tagged `verified` or `unverified` for phase 5.

### Phase 5 — Knowledge base: human review — 1 day

- **Owner skill:** human
- Review the ~15 highest-leverage cards against the videos for every numeric rule (auto-captions garble numbers); flip `unverified` → `verified` or correct the rule; cards whose rule cannot be verified from the material stay `qualitative`.
- Done when: no `unverified` tag remains on the checklist-driving cards (the ~20 that back `trade_plan` items).

### Phase 6 — Skill wiring — ½ day

- **Owner skill:** skill-creator
- `chart-analyst/SKILL.md`: triggers on crypto symbols and chart / position / risk / alert vocabulary; requires every call to name the thesis and the invalidation; forbids probabilities and conviction numbers; loads cards on demand.
- Done when: the skill answers "analyse BTC 1d and the risk on my long from 84k at 2×" with one `analyze_symbol`, one `position_risk`, one `trade_plan`, no file artifacts, in under 30 s wall time.

- Also done when: a fresh session routes the three sample asks from 0118 phase 8 and produces a `trade_plan` with all ten checks on the first attempt. The close itself (Mode 4 review, ADR-0110 → `accepted`, `git mv` to `done/`) is the architect's ceremony, not a phase.

## Risks and open points

- **Transcript fidelity.** Many lessons depend on the on-screen chart. Cards mark rules that could not be verified from captions as `qualitative`.
- **Base rates.** The curriculum itself teaches that most reversal patterns fail; the catalog must carry that posture (continuation first, reversal needs confirmation) rather than surface every pattern as a signal.
- **Scope creep.** The curriculum covers ~500 topics; this plan encodes the ~20 that drive the checklist and leaves the rest as cards for the agent to consult.
- **Attribution and licensing.** Cards are paraphrased personal notes kept in a private repository; the public repository carries no source names, links or transcript text.

## What this plan does NOT do

- No backtesting of the checklist or its detectors; the method is discretionary and the engine is gone (ADR-0109). A later plan could score `trade_plan` verdicts against realised outcomes without reviving the engine.
- No new data sources; every check reads cached bars and the surviving context tools.
- No automatic trade sizing beyond the R budget already in `position_risk`; no execution.
- No SMC / ICT constructs (order blocks, fair-value gaps) as detectors or scored evidence (research §2).
- No UI work beyond what `trade_plan` publishes through the existing `chart.annotations` channel.

## Implementation log

> Written by the phase's owner skill as its commit lands: one row per phase, then the close block. **The phases above are the contract; this section records what happened.** Observations, never conclusions: no pass list, no self-assessment. Deviations and unmet done-whens are always disclosed, with the commit and without justification. The `commit` cell says `committed with this row` when written; the next phase backfills the SHA. Resume notes for a session cleared mid-phase go under `### Notes` and are deleted when the phase lands.

| phase | owner | state | commit |
|---|---|---|---|
| 0: ADR-0110 | architect | not started |  |
| 1: Detectors | dev | not started |  |
| 2: Candlestick catalog | dev | not started |  |
| 3: `trade_plan` and `position_risk.plan_checks` | dev | not started |  |
| 4: Knowledge base: extraction and concept cards | skill-creator | not started |  |
| 5: Knowledge base: human review | human | not started |  |
| 6: Skill wiring | skill-creator | not started |  |

### Notes

_(Deviations from the plan, with the commit. Done-whens not satisfiable as stated, and what was done instead. Followups noticed and not acted on. Resume notes while a phase is checkpointed. One line each. Empty is fine.)_

### Close triggers

_(Facts for the architect's close review. No recommendations.)_

- **What shipped:** feature / removal / docs-chore-only
- **Public surface changed:** MCP tools, routes, SSE events, settings keys, skills (list them, or none)
- **Knowledge base:** card count and the private-repo commit that holds them
- **Gate at the tip:** the commands run (`uv run pytest`, `ruff`, `pyright`, `pnpm` checks), exit codes, test counts
- **Outstanding `human` phases:** which, or none

## Followups (after this lands)

- Verdict journal: persist each `trade_plan` verdict and score it against the next N closed bars (process score vs outcome).
- Extend `stages.py` and `measured_move.py` to 4h once the 1d / 1w rules have been reviewed in use.
