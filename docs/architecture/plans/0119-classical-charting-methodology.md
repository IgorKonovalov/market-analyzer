# 0119 — Lean refocus, part 2: classical-charting methodology (knowledge base, detectors, trade plan)

> **Status:** in-progress (2026-12-13)
> **Created:** 2026-12-13
> **Owner skill(s):** dev (phase 0 acquisition tooling, phases 6–8), architect (phases 1–2 reading, phase 4 ADR), human (phase 3), skill-creator (phases 5, 9 — skill references in the private skills repo)
> **Depends on:** [0118 — prune](done/0118-lean-refocus-prune.md) (positions store, `position_risk`, `chart-analyst` skill shell, clean chart).
> **Related ADRs:** [0023](../adrs/0023-technical-analysis-surface.md), [0029](../adrs/0029-advisory-recommendation-boundary.md), [0045](../adrs/0045-candlestick-pattern-span-delivery.md), [0048](../adrs/0048-classical-chart-pattern-detection.md), [0084](../adrs/0084-market-structure-as-distinct-trend-read.md), [0099](../adrs/0099-user-drawing-readback-and-advisory-positions.md), [0109](../adrs/0109-lean-refocus-crypto-chart-analysis.md). New **ADR-0110 — Checklist trade plan replaces fused conviction** (phase 4).
> **Research basis:** [research/2026-12-lean-refocus-best-practices.md](../research/2026-12-lean-refocus-best-practices.md) §2, §3.

## TL;DR

The owner wants the agent to analyse charts and frame trades **the way a specific classical-charting curriculum teaches it**. The curriculum is three video series, referenced only from the private skills repository, never from here: a daily-education series of short lessons (3–6 min each, ~32 h), a trading-wisdom lesson series (~5 h), and long-form market walkthroughs (~5 h); ~41 h in all, measured 2026-12-13. The brief is **all** of it, not a sample: every lesson's captions **and** stills of the chart as the presenter draws on it.

The **short lessons and the wisdom lessons are the foundation**: they define the rules. The **long-form walkthroughs are confirmation**: they show the rules applied, and every rule records whether the walkthroughs confirm it, add nuance or contradict it. The method is a discretionary checklist: trend first; a diagonal break only *alerts*, the horizontal or lower-high break *confirms*; confirmation by close, N closes, percent filter or volume; the stop sits where the thesis is invalidated at a key horizontal level, never a money stop; targets from the measured move and overhead structure, with polarity; a minimum reward to risk; higher timeframe sets bias, lower timeframe gives the entry; most reversal patterns fail, so ride trends.

**The knowledge base comes first.** The detectors' rules, their numeric defaults and their golden-test geometry are taken from a reviewed digest of the curriculum, not guessed; the skill's concept cards are written from the same digest. Then this plan adds the **deterministic detectors** the method needs, a **`trade_plan` tool that is the checklist itself** (each item pass / fail / pending / n.a. with the measured fact, no conviction scalar), and the candlestick patterns the digest defines.

## Problem

After 0118 the agent has facts (levels, structure, patterns, derivatives context) and risk arithmetic, but no **method** for turning them into a trade frame. Left to itself it will narrate every pattern as a signal, pick stops by distance rather than by where the thesis breaks, and hedge with probabilities. The owner already follows a specific classical-charting method and wants the agent to apply *that* method, the same way every time. Three things are missing: the method written down where the skill can load it; the deterministic measurements it needs (confirmation state, two-level filter, retest outcome, measured move, stage); and the checklist that joins them. Much of the curriculum lives on the chart rather than in the narration, so captions alone under-read it.

## Target shape after 0119

### MCP tools (one new: `trade_plan`)

| Tool | Change |
|---|---|
| `analyze_symbol` | Output reshaped to the curriculum's vocabulary: trend (MA ladder, structure, stage 1–4, relative strength vs BTC), key levels with polarity history and last-test outcome, active chart and candle patterns **with confirmation state and measured-move target**, two-level-filter state, retest state, divergences (regular + hidden), volume read (breakout volume ratio, volume trend in consolidation), squeeze state, ATR and vol state. Still facts only. |
| `detect_chart_patterns` | Gains `confirmation`, `measured_move`, `obstacle` fields. |
| `multi_timeframe_analysis` | Returns an explicit `htf_bias` / `mtf_structure` / `ltf_trigger` triple and whether they agree. |
| **`trade_plan`** (new) | The checklist (below). Takes `symbol`, `timeframe`, optional `side` (omitted: both sides, each with its verdict) and optional `position_id`; publishes the plan's levels to the chart. Advisory-labelled (ADR-0029). |
| `position_risk` | Gains `plan_checks`: the same checklist evaluated against an *open* position (thesis still valid? invalidation intact? HTF still agrees? opposing pattern or failed retest at the level?) with a deterministic `action` of `hold` / `trim` / `exit` (ADR-0110) and every cue that fired; and `stop_candidates`: the structural stops for the open side (the level whose break would invalidate the thesis, the last confirmed higher low / lower high, a flipped level), the 8 and 34 EMA as trailing references, each with the buffer applied and its distance in price, % and R. Which stop to use stays the agent's call, from the management cards. |

### The checklist (`TradePlan`)

Numeric thresholds are **defaults, not truths**: the curriculum itself leaves most of them to the trader's style, and markets rhyme rather than repeat. What matters is one fixed default per threshold (determinism) and that every check reports which rule fired and at what value, so the owner judges the call, not the number. Only the **verdict-driving** values (the R:R gate, the stop-at-invalidation rule) are verified against the source. Defaults come from the digest's `parameters.md`, accepted in phase 3; [ADR-0110](../adrs/0110-checklist-trade-plan.md) carries the full rule for each item.

| # | Item | Measured by | Pass rule |
|---|---|---|---|
| 1 | Higher-timeframe bias agrees with the side | `multi_timeframe_analysis` | HTF not opposed: a long is opposed by a close below a falling SMA 200 or stage 4 (short mirrors); neutral passes |
| 2 | Thesis names a key horizontal level | `detect_levels` + polarity | ≥ 2 separate tests (≥ 10 bars apart, ≥ 3× ATR excursion) or a polarity flip; zone ±1% or touch span |
| 3 | Confirmation | `confirmation.py` | `pass`: ≥ 1 close beyond the zone edge (wick never counts); reports 2 closes, 3% filter, breakout volume ≥ 1.5× prior-20 mean and which fired; `pending`: no close beyond yet; `fail`: closed back inside |
| 4 | Two-level filter (if entry follows a trendline break) | `two_level_filter.py` | horizontal / lower-high (higher-low) break happened, not just the diagonal |
| 5 | Retest status | `retest.py` | throwback / pullback held, or n.a. if no retest yet |
| 6 | Stop = invalidation | `position_risk` | stop beyond the key level's far zone edge, placed 1% beyond it; never a money, percent or MA stop |
| 7 | Target from measured move or structure | `measured_move.py`, `detect_levels` | first target = measured move (log) capped by the first qualifying level; 1.618 extension in blue sky |
| 8 | Reward to risk at the first target | arithmetic | entry = last close (retest R:R reported); ≥ 3 → `plan`; 2 ≤ R:R < 3 → `watch`; < 2 → `no_trade`. The gate is the curriculum's; the watch band is this plan's addition |
| 9 | Context risk | `derivatives_snapshot` | funding not beyond its trailing 90th / 10th percentile against the side; OI not stacking with price into the entry |
| 10 | Candlestick context | `patterns.py` | no opposing reversal candle at the level in the last 5 bars |

Verdict is one of `plan` / `watch` / `no_trade` and is **derived from items 1, 3, 6, 7, 8 only**; the rest are reported: `no_trade` if 1, 3, 6 or 7 fails or R:R < 2; `plan` if 1, 3, 6, 7 pass and R:R ≥ 3; otherwise `watch` (R:R in the band, item 3 `pending`, or a verdict item `n.a.` for lack of data). There is no numeric conviction. Every item carries the fact that justified it and the source bar timestamp.

### Python additions (`analysis/`)

| Module | Rules |
|---|---|
| `confirmation.py` | `close_beyond`, `n_closes_beyond(n)`, `pct_filter(pct)`, `volume_ratio` for a (level, direction) on closed bars. |
| `two_level_filter.py` | State machine: trendline break → `armed`; horizontal or lower-high / higher-low break → `confirmed`; price back inside → `failed`. Over confirmed pivots only. |
| `retest.py` | Throwback (bullish retest from above) and pullback (bearish retest from below) of a broken level; outcome `held` / `failed` / `pending`. Records polarity flips on `Level`. Also the failed break: spring (false breakdown, recaptured within N bars) and upthrust (false breakout, lost within N bars), each a signal the other way. |
| `measured_move.py` | Pattern height projected from the breakout for rectangles, flags, triangles, head-and-shoulders, double tops/bottoms; obstacle = first clustered level inside the projection. |
| `stages.py` | Stage 1–4 from the slope and position of the stage MA (SMA 30 on 1w, SMA 210 on 1d; flat under 1% per 10 bars). |
| `bars.py` | Inside bar, double-inside break, outside bar, narrow-range bar, equilibrium-tightening consolidation. |
| `chart_patterns.py` (+) | Rectangle (box), flag, pennant, high-and-tight, triple top / bottom, rounding top / bottom, cup and handle, broadening and right-angled broadening, channel; each with its horizontal trigger level, invalidation and height for `measured_move.py`. |
| `ma_ladder.py` | The 8 EMA / 34 EMA / 20 SMA / 50 SMA / 200 SMA stack: price position, stack order, fanned / flattening, slope and distance; trend state vs the 200 SMA; nearest MA support or resistance for trailing. |
| `relative_strength.py` | Symbol vs BTC ratio on the same timeframe: trend and new highs / lows of the ratio. Reads cached BTC bars; no new source. |
| `divergence.py` (+) | Double / triple divergence and a strength grade (strong / medium / weak) on the existing regular and hidden detector. |
| `squeeze.py` | Bollinger band-width percentile; squeeze on / off. |
| `indicators.py` (+) | RSI failure swing, golden / death cross, first test of a MA since a cross. |
| `patterns.py` (+) | Each hit gains its location against the Bollinger bands (at the matching band or not). The candlestick patterns the digest defines. Expected: pinbar, high-wave, hikkake, tweezer top / bottom, belt hold, abandoned baby, three inside up / down, inverted hammer, shooting star, dragonfly / gravestone doji, spinning top, long-legged doji, rising / falling three methods, star; the digest is the authority, this list is not. |
| `advisor/checklist.py` | `TradePlan`, `PlanCheck`, verdict rule. |

All trailing (no lookahead), pure functions over `Sequence[Bar]`, deterministic. Pivots are confirmed pivots timestamped at the confirmation bar (research §2). Module and rule names stay generic; no source names enter this repository.

## Phases

Phases 0–3 build and review the **digest**, and phase 5 turns it into skill cards, all in `~/Work/LLM_Skills/projects/market-analyzer/` (private); nothing from them is committed here except their Implementation log rows. The architect reads; the skill-creator writes skill content from the digest only, never from raw captions or stills. Phases 4 and 6–8 consume the reviewed digest. Estimates are guesses until phase 0 measures throughput.

### Phase 0 — Acquisition: captions, stills, manifest — ½ day + unattended run

- **Owner skill:** dev
- **What:** a resumable fetcher (tooling, not a skill change; it lives beside the knowledge base in the private repo because its source list is private) that, per video, pulls English auto-captions and a 720p video-only stream, extracts timestamped stills of the chart being drawn on, tiles them into contact sheets, then deletes the video. A manifest records every playlist item's terminal state.
- **Files touched (private repo):** `knowledge/sources.yaml`, `knowledge/fetch.py`, `knowledge/manifest.jsonl`, `knowledge/.gitignore` (`raw/`, `stills/`, `video/`).
- **Stills rule:** sample at 1 fps; keep the last frame before each scene change (the finished drawing) and the final frame; drop near-duplicates by perceptual hash; label each still with its timestamp so it aligns with the caption line. Tile at most 9 stills per contact sheet.
- **Disk:** measured 2026-12-13: 720p H.264 screen recordings run ~2.4 MB/min (~6 GB for all ~41 h if kept); `/home` had 105 GB free. Streaming download → extract → delete keeps peak use under 1 GB.
- **Done when:** every playlist item has one manifest row in state `ok`, `no_captions` or `unavailable` (with the yt-dlp error); every `ok` and `no_captions` item has its contact sheets; a re-run fetches nothing new; no video file remains on disk.

### Phase 1 — Reading the foundation: short lessons and wisdom lessons — 4–5 days

- **Owner skill:** architect
- **What:** read every short lesson and every wisdom lesson as captions **plus** contact sheets and write the digest. These two series are the **foundation**: only they define a rule.
- **Files touched (private repo):** `knowledge/digest/lessons/<lesson-id>.md`, `knowledge/digest/themes/<theme>.md`, `knowledge/digest/coverage.md`, `knowledge/digest/parameters.md`, `knowledge/digest/conflicts.md`.
- **Per lesson:** the rules taught (definition, identification, confirmation, stop, target, failure mode, base rate), each numeric value tagged `verified` (read off the chart or stated unambiguously), `unverified` (captions only, may be garbled) or `qualitative`, and the stills that show it by timestamp.
- **Per theme** (candlesticks; chart patterns; confirmation and levels; trend, MAs and stages; volume; oscillators and divergence; accumulation / distribution; trading wisdom: risk, psychology, process; **position management**: hold / trim / exit, stop placement and trailing on an open trade, partial profits, time stops): the consolidated rules with their source lesson ids and one worked example per rule, described in enough geometric detail to rebuild as synthetic bars.
- **`parameters.md`:** one row per numeric threshold the checklist and detectors use (prior tests for a key level, N closes, % filter, volume ratio, stop buffer, R:R gate and watch band, stage MA periods, squeeze percentile, pattern tolerances), each with value, theme, source lesson ids and tag. It marks which rows drive a `trade_plan` item and which of those drive the **verdict**. Where the curriculum gives no number or leaves it to the trader, the row proposes a default, tagged `qualitative`; readers record what they see and do not dig further for exact values.
- **Rules:** a lesson in both series is read once and listed under both; two foundation lessons that disagree go to `conflicts.md` with both ids; `no_captions` lessons are read from their stills and marked so in `coverage.md`.
- **Done when:** every foundation lesson in the manifest has a lesson note and a `coverage.md` row mapping it to at least one theme (or `unavailable`); every numeric value carries a tag; `parameters.md` has a row for every bracketed value in this plan's checklist and module tables.

### Phase 2 — Reading the walkthroughs: confirmation pass — 1 day

- **Owner skill:** architect
- **What:** read the walkthroughs (captions plus contact sheets) against the theme digests. Walkthroughs **confirm**; they never introduce or overwrite a rule.
- **Files touched (private repo):** `knowledge/digest/lessons/<walkthrough-id>.md`, `knowledge/digest/themes/<theme>.md` (a `## In the walkthroughs` section), `knowledge/digest/conflicts.md`, `knowledge/digest/coverage.md`, `knowledge/digest/process.md`.
- **Per rule:** `confirms` / `nuances` / `contradicts` / `not shown`, each with walkthrough id and timestamp. A contradiction goes to `conflicts.md`; the rule is unchanged until phase 3. Something only the walkthroughs show becomes a `walkthrough-only` note, `qualitative`, never a rule.
- **Also:** `process.md`, the top-down workflow as the walkthroughs apply it (trend → level → confirmation → stop → target → R:R → size), with one worked example traced end to end; and the same for an **open position** (long already on: is the thesis intact, which structural stop, hold / trim / exit).
- **Done when:** every walkthrough is in `coverage.md`; every theme rule has its walkthrough verdict; every `contradicts` has a `conflicts.md` entry.

### Phase 3 — Human review of the digest — 1 day

- **Owner skill:** human
- **What:** accept or change the proposed defaults in `parameters.md` as a table pass; verify against the stills only the verdict-driving rows (R:R gate, stop-at-invalidation rule) and the rules they cite; resolve `conflicts.md`.
- **Done when:** every checklist-driving `parameters.md` row has an accepted default; every verdict-driving row is `verified` or carries the owner's explicit choice; every `conflicts.md` entry has a resolution.

### Phase 4 — ADR-0110 — ½ day

- **Owner skill:** architect
- **What:** ADR-0110 — Checklist trade plan replaces fused conviction. Records: the checklist replaces the ADR-0068/0071/0075 conviction pipeline (deleted by 0118); the verdict rule (items 1, 3, 6, 7, 8 only; `plan` / `watch` / `no_trade`); the R:R gate and watch band at their reviewed values; no probabilities or conviction scalars, and if one ever is emitted it must be logged and Brier-scored (research §2); ADR-0029's advisory label on `trade_plan` and `position_risk`. Thresholds are cited as "the reference curriculum", never by name.
- **Files touched:** `docs/architecture/adrs/0110-checklist-trade-plan.md`, `docs/architecture/adrs/README.md`, this plan (bracketed values replaced by reviewed ones).
- **Done when:** ADR-0110 committed as `proposed`; its checklist and this plan's agree item for item; no bracketed provisional value remains in this plan.
- **Owner decisions (2026-12-13):** an unconfirmed setup is `watch` (item 3 `pending`); entry for R:R is the last close; no `side` returns both sides; `plan_checks` carries a deterministic `hold` / `trim` / `exit`.

### Phase 5 — Concept cards from the digest — 1–2 days

- **Owner skill:** skill-creator
- **What:** turn the reviewed digest into `chart-analyst` references the agent loads on demand. Input is the digest only.
- **Files touched (private repo):** `skills/chart-analyst/references/cards/<slug>.md`, `references/process.md`, `references/tool-map.md`, `references/chart-map.md`.
- **Card shape:** definition, identification rules, confirmation, stop placement, target rule, failure mode and base rate, walkthrough verdict, one example, source lesson ids carried over from the digest, and each numeric rule's tag.
- **Also:** `tool-map.md`, which card is backed by which detector or tool field (planned names; phase 9 refreshes them) and which stay agent judgment (accumulation / distribution phases, pattern morphing, "does this level matter"); `chart-map.md`, which concepts are drawable and how (`annotate_chart` kinds: level, trendline, pattern envelope, measured-move projection, stage label).
- **Done when:** every digest theme rule maps to a card (listed in `knowledge/digest/coverage.md` as lesson → theme → card); every card names its source lesson ids; no card states a rule or number the digest lacks.

### Phase 6 — Detectors — 4–5 days

- **Owner skill:** dev
- **What:** the `analysis/` modules above, defaults from the reviewed `knowledge/digest/parameters.md`, golden tests on synthetic bars that reproduce a digest worked example's geometry (no source material, still or name is committed).
- **Files touched:** `src/market_analyser/analysis/{confirmation,two_level_filter,retest,measured_move,stages,bars,squeeze,indicators,chart_patterns,ma_ladder,relative_strength,divergence,types}.py`, `tests/analysis/`.
- **Done when:** each detector has a golden test on a synthetic fixture reproducing one worked example, named by geometry (e.g. `rectangle_breakout_measured_move`, `spring_recaptured_within_n_bars`, `ma_ladder_fanned_uptrend`, `double_bullish_divergence_strong`); `analyze_symbol` on BTC 1d warm returns in < 1 s; gate green.

### Phase 7 — Candlestick catalog — 1 day

- **Owner skill:** dev
- **What:** extend `patterns.py` with every candlestick pattern the candlestick theme digest defines, each with its context rule (e.g. a hanging man needs a bearish confirmation close) in its docstring.
- **Files touched:** `src/market_analyser/analysis/patterns.py`, `tests/analysis/test_patterns.py`.
- **Done when:** one detection test per pattern; every candlestick card in `tool-map.md` points at a pattern id that exists; gate green.

### Phase 8 — `trade_plan` and `position_risk.plan_checks` — 1–2 days

- **Owner skill:** dev
- **What:** `advisor/checklist.py` and the `trade_plan` MCP tool; `position_risk` gains `plan_checks` (with the ADR-0110 `action`) and `stop_candidates`; both publish chart annotations (key level, invalidation, stop, targets, measured-move projection). Implements ADR-0110 exactly; it flips to `accepted` at close.
- **Files touched:** `src/market_analyser/advisor/checklist.py`, `src/market_analyser/api/mcp_tools/trade_plan.py`, `src/market_analyser/api/mcp_tools/position_risk.py`, `tests/advisor/`.
- **Done when:** `trade_plan("BTC-USD","1d","long")` returns in < 2 s warm with all ten checks populated; a `no_trade` fixture (R:R 1.4) and a `plan` fixture (R:R 3.2, confirmed, HTF agrees) pass, adjusted only if phase 3 moved the gate; `trade_plan` without `side` returns a long and a short checklist; a fixture with R:R 3.2 and no close beyond the level returns `watch` with item 3 `pending`; `position_risk` on a long from 84 000 above a flipped level at 82 000 and a higher low at 80 500 returns both as `stop_candidates`, nearest first, each with its R distance; the same long returns `action="exit"` after one close below its invalidation, `"trim"` on the first 8 EMA test, `"hold"` otherwise; gate green.

### Phase 9 — Skill wiring — ½ day

- **Owner skill:** skill-creator
- **What:** `chart-analyst/SKILL.md` loads cards on demand, requires every answer to name the thesis and the invalidation, forbids probabilities and conviction numbers; `tool-map.md` refreshed to the real field names from phases 6–8.
- **Files touched (private repo):** `skills/chart-analyst/SKILL.md`, `references/tool-map.md`.
- **Done when:** the skill answers "analyse BTC 1d and the risk on my long from 84k at 2×" with one `analyze_symbol`, one `position_risk`, one `trade_plan`, no file artifacts, in under 30 s wall time; the skill answers "I'm long ETH from 3 200, keep or exit, and where should my stop be?" by naming the thesis, whether it still holds, one structural stop from `stop_candidates` with its reason, and the `plan_checks` action with the cue that fired; a fresh session routes the three sample asks from 0118 phase 8 and produces a `trade_plan` with all ten checks on the first attempt. The close (Mode 4 review, ADR-0110 → `accepted`, `git mv` to `done/`) is the architect's ceremony, not a phase.

## Risks and open points

- **Reading cost.** ~41 h of captions (~0.5M tokens) plus contact sheets (~1–2 per lesson). Phase 1 reads theme batches in parallel subagents; coverage is checked against the manifest, not against memory.
- **Stills heuristic.** Scene-change detection may miss slow, incremental drawing or keep cursor jitter. Phase 0 tunes the threshold on a handful of lessons before the full run; the final frame is always kept.
- **Transcript fidelity.** Captions garble numbers; a rule seen neither on the chart nor stated clearly stays `unverified` until phase 3.
- **Missing items.** A private or deleted video is `unavailable`; a lesson without captions is read from stills. Both are visible in `coverage.md`, never silently dropped.
- **Base rates.** The curriculum teaches that most reversal patterns fail; the catalog carries that posture (continuation first, reversal needs confirmation) rather than surfacing every pattern as a signal.
- **Scope creep.** The curriculum covers ~500 topics; the detectors encode the ~20 that drive the checklist and the rest stay cards for the agent to consult.
- **Attribution and licensing.** Cards are paraphrased personal notes in a private repository; stills and captions are gitignored even there; this repository carries no source names, links, stills or transcript text.

## What this plan does NOT do

- No backtesting of the checklist or its detectors; the method is discretionary and the engine is gone (ADR-0109). A later plan could score `trade_plan` verdicts against realised outcomes.
- No new data sources for the sidecar; every check reads cached bars and the surviving context tools.
- No automatic trade sizing beyond the R budget already in `position_risk`; no execution.
- No SMC / ICT constructs (order blocks, fair-value gaps) as detectors or scored evidence (research §2).
- No detectors for tools the curriculum teaches but its author does not use (parabolic SAR, TD Sequential, Aroon, TSI, RVI, Coppock, PPO, DSS, Chaikin oscillator, Renko, point-and-figure, Heikin Ashi, pitchfork, Gann); they stay cards. No gap or island detectors (crypto trades continuously).
- No UI work beyond what `trade_plan` publishes through the existing `chart.annotations` channel.
- No retained video: videos are deleted after still extraction.

## What this removes

The orphaned `SectorMomentum` and `ConstituentReturn` types in `analysis/types.py` (no users since 0118), replaced by `relative_strength.py`. Otherwise nothing in code: the fusion conviction pipeline this replaces was already deleted by 0118. The provisional thresholds in this plan are removed in phase 4 in favour of reviewed values.

## Amendments

- 2026-12-13: knowledge base moved ahead of the ADR and the dev phases (detector rules and thresholds now come from reviewed cards); acquisition adds video stills of the chart being drawn on; short and wisdom lessons are the foundation and walkthroughs confirmation only; `parameters.md` and `conflicts.md` added; stop buffer and missing-video handling specified; review count aligned to ~20 checklist-driving cards; the separate candlestick-catalog file dropped (the cards are the catalog).
- 2026-12-13: phase 0 (acquisition tooling and run) moved from skill-creator to dev; skill-creator only edits skills (phases 1, 2, 8 write the `chart-analyst` references and `SKILL.md`).
- 2026-12-13: reading split from card writing: the architect reads every lesson into a private digest (phases 1–2), the human reviews the digest (phase 3), and skill-creator builds cards from the reviewed digest only (phase 5); dev reads thresholds and example geometry from the digest. Phases renumbered 0–9.
- 2026-12-13: thresholds are approximate defaults, not truths: phase 3 becomes a defaults pass with source verification only for verdict-driving rows (R:R gate, stop rule); readers stop chasing exact values; the R:R watch band is labelled this plan's addition.
- 2026-12-13: live position management ("I am long, hold or exit, where is my stop?") is a first-class use alongside entries and exits on new trades: readers record management rules as their own kind; a `position-management` theme and an open-position walk-through in `process.md`; `position_risk` gains `stop_candidates`; phases 8 and 9 done-whens cover the open-position ask.
- 2026-12-13: gap analysis of the digest against `analysis/`: phase 6 adds the missing chart patterns (rectangle, flag, pennant and others), an MA ladder read, springs and upthrusts in `retest.py`, double divergence with grades, relative strength vs BTC and candle location against the bands; `stop_candidates` gains the 8 / 34 EMA; tools the author does not use stay cards; phase 6 re-estimated to 4–5 days.
- 2026-12-13: phase 4 replaced every provisional bracket with the phase 3 values (stage MA 210 on 1d, not 150; stop buffer 1% beyond the far zone edge) and wrote the verdict rule out in full; owner decisions: item 3 gains `pending` (an unconfirmed setup is `watch`), R:R entry is the last close, no `side` returns both sides, and `plan_checks` gains a deterministic `hold` / `trim` / `exit` (was facts only); phase 8 done-when extended to match.

## Implementation log

> Written by the phase's owner skill as its commit lands: one row per phase, then the close block. **The phases above are the contract; this section records what happened.** Observations, never conclusions: no pass list, no self-assessment. Deviations and unmet done-whens are always disclosed, with the commit and without justification. The `commit` cell says `committed with this row` when written; the next phase backfills the SHA. Resume notes for a session cleared mid-phase go under `### Notes` and are deleted when the phase lands.

| phase | owner | state | commit |
|---|---|---|---|
| 0: Acquisition: captions, stills, manifest | dev | done 2026-12-13 | 397a8c0; private repo a819d58..c91a2ec |
| 1: Reading the foundation | architect | done 2026-12-13 | f81784f; private repo e185184, b7d8ac6, 62f12e3 |
| 2: Reading the walkthroughs | architect | done 2026-12-13 | ee5a55d; private repo e361b78 |
| 3: Human review of the digest | human | done 2026-12-13 | 17211ab; private repo edbe581, 58b9ec9 |
| 4: ADR-0110 | architect | done 2026-12-13 | 8fddab8 |
| 5: Concept cards from the digest | skill-creator | done 2026-12-13 | 95c7e94; private repo 5cbc949 |
| 6: Detectors | dev | done 2026-12-13 | committed with this row; deviations in Notes |
| 7: Candlestick catalog | dev | not started |  |
| 8: `trade_plan` and `position_risk.plan_checks` | dev | not started |  |
| 9: Skill wiring | skill-creator | not started |  |

### Notes

_(Deviations from the plan, with the commit. Done-whens not satisfiable as stated, and what was done instead. Followups noticed and not acted on. Resume notes while a phase is checkpointed. One line each. Empty is fine.)_

- Phase 0, manifest: 527 items, 526 `ok`, 1 `unavailable` (private video); 7,398 stills on 1,063 contact sheets; re-run fetched 0; no video or audio left on disk (private repo c91a2ec).
- Phase 0, captions: 416 auto, 12 manual, **98 local whisper.cpp transcripts** (`captions: whisper` in the manifest). YouTube's caption endpoint answered HTTP 429 for those 98 from every IP tried while their video downloads succeeded; their saved audio was transcribed locally (large-v3-turbo, greedy decoding) and deleted (private repo 05a70f0, eda8827, aea6da3).
- Phase 0, whisper transcripts spell jargon phonetically (e.g. "Kijin Sen" for Kijun-sen) and are not cased like captions; a keyword search over `raw/` needs loose patterns for those 98 lessons.
- Phase 0, stills rule extended: each kept still is also saved at native ≤720p beside the 640×360 sheet tiles, because tile text is unreadable (private repo ece931d).
- Phase 0, files beyond the list: `knowledge/status.py` (read-only run status); fetcher modes `--captions-only`, `--transcribe`, repeatable `--proxy` (one paced worker per exit IP) and a transient `captions_pending` state, none left in the manifest (private repo 18b7e67..aea6da3).
- Phase 1, digest: 523 lesson notes (522 read, 1 `unavailable`), 10 theme digests, `parameters.md` 197 rows (24 verdict-driving), `conflicts.md` 59 entries (11 verdict-affecting), `coverage.md` 523 rows; one lesson (options terminology) feeds no rule (private repo e185184, b7d8ac6, 62f12e3).
- Phase 1, reading done by subagents: Sonnet readers wrote the lesson notes (pilot of 15 checked against stills first), Opus agents wrote the theme digests and the cross-theme files from the notes only; the architect checked the verdict-driving sources (3:1 gate, stop at invalidation) against the native stills.
- Phase 1, themes beyond the list: `indicators-volatility` and `position-management` added; rule kind `management` added to the note template mid-run, so notes from roughly the first 285 daily lessons carry management rules under other kinds (the position-management digest mined all notes).
- Phase 1, two wisdom lessons were first read by sampling every other caption line; those notes were discarded and re-read in full. Reader-inferred management bullets were dropped at the theme step and are listed per theme.
- Phase 2, walkthroughs: 4 read (Sonnet readers, a walkthrough addendum to the reader prompt: applications, not rules); each theme's `## In the walkthroughs` table gives every rule a verdict: 402 rules, 194 `confirms`, 60 `nuances`, 1 `contradicts` (double-bottom grading), 147 `not shown` (private repo e361b78).
- Phase 2, verdict-driving rows: no walkthrough states a reward-to-risk ratio, so the 3:1 gate and the obstacle check are `not shown` (the gate rests on the phase 1 still check); stage analysis is `not shown`, so item 1's stage input rests on the foundation alone.
- Phase 2, `conflicts.md` gains one `contradicts` entry and two owner questions raised by nuances: the moving average as the thesis level and stop (reported by four themes; affects item 6 and `stop_candidates`) and the label below a rising 200 SMA; 62 entries, 12 verdict-affecting.
- Phase 2, files beyond the list: `_reader/walkthrough-addendum.md`, `_reader/verdict-prompt.md`, `_reader/process-prompt.md` (the prompts the run used).
- Phase 3, review run as an owner-and-architect session: the owner chose every checklist-driving row one at a time from a recommendation, and the detector, position-management and card-only rows module by module; the architect recorded the choices in `parameters.md` `## Owner decisions (phase 3)` and `conflicts.md` (private repo edbe581, 58b9ec9).
- Phase 3, owner changes from the proposed defaults: MA flat threshold 1% per 10 bars (not 0.5%); stage MA 30w on 1w and 210 on 1d (plan bracket said 150); stop buffer 1% beyond the zone's far edge; blue-sky first target the 1.618 extension; regular divergence on OBV and RSI, OBV first; the 2-day time stop dropped; base rates qualitative only on cards. Plan brackets otherwise accepted as written: 2 prior tests, 2 closes, 3%, 1.5x volume, 3:1 gate, 2-3 watch band.
- Phase 3, no still re-check in this session: the verdict-driving sources (3:1 gate, stop at invalidation) were checked against the stills in phase 1 and accepted as `verified`.
- Phase 4, four verdict gaps the plan left open went to the owner, not guessed (see Amendments); ADR-0110 also records that `position_risk`'s existing `structure_minus_atr` stop rule stays an owner setting, while `stop_candidates` and `trade_plan` use the 1% zone-edge buffer.
- Phase 5, cards: 58 concept cards plus an index; all 402 digest theme rules mapped, each to exactly one card; `coverage.md` gains the card column (527 rows; 2 without a card: the unavailable lesson and the one feeding no rule) (private repo 5cbc949).
- Phase 5, method: the architect-session drew the card roster and cut one input bundle per card (rule blocks, walkthrough rows, parameter rows, conflict entries); eight writer subagents wrote from the bundles and the owner decisions only; a script checked rule-id coverage, source ids against the lesson notes, base-rate percentages and numbers absent from the bundle. Invented example prices (seven examples) were replaced by the digest's geometry; arithmetic derived from owner defaults (zone edges, the no-entry band) was kept and labelled.
- Phase 5, no skill evals run (owner: skip); phase 9's done-whens test the wired skill. `SKILL.md` still says the cards do not exist yet; phase 9 rewires it.
- Phase 5, open for the owner: R:R on the log or the linear measured move (owner set log for crypto measured moves; one rule says compute R:R on the conservative linear one); the inside-bar stop at the mother bar's or the inner bar's extreme; a 25-30% drawdown add trigger in `parameters.md` that the averaging-down conflict decision does not allow (the card follows the decision); one rule calls the loss of a wedge's higher low an exit, while ADR-0110 `exit` fires only on the invalidation close; descriptive frequencies (share of price inside the bands, value-area share) left off the cards as base-rate-like.
- Phase 5, harness: `link.sh --check` fails on a missing `.claude/knowledge` link; the knowledge directory was added in phase 0 and never linked; skills links are intact.
- Phase 6, files beyond the list (owner chose at the restate to wire the reads into the public tools): `analysis/levels.py` (`key_levels`), `analysis/snapshot.py` (13 new `ConditionSnapshot` fields), `api/mcp_tools/analyze_symbol.py` (BTC benchmark fetch for relative strength, `benchmark_symbol`), `api/mcp_tools/_shared/chart_patterns_response.py` and `api/mcp_tools/detect_chart_patterns.py` (hits enriched with `confirmation` and `obstacle`; descriptions list the new patterns), `tests/api/test_analyze_symbol_tool.py`, `tests/api/test_detect_chart_patterns.py` (its unknown-pattern example `cup_and_handle` is now a real pattern; changed to `diamond_top`), `tests/analysis/test_snapshot.py` (field-set pin). `multi_timeframe_analysis` not wired.
- Phase 6, `ChartPatternHit` gains `trigger_level`, `invalidation`, `height`, `measured_move`, `confirmation`, `obstacle`; the last two are filled outside the detector (`measured_move.enrich_pattern_hits`) so a hit at bar i stays identical on `bars[0..=i]`. Orphaned `ConstituentReturn` / `SectorMomentum` removed from `types.py`. `pnpm gen-types:check`: no drift (neither model is emitted).
- Phase 6, constants with no digest value, marked ours in code: flag pole lookback 30 bars, pole ≥ 4 ATR and ≥ 1 ATR per bar (ATR at the pole origin); rounding rim tolerance 5%, depth ≥ 3 ATR, floor band 25% of depth holding ≥ 40% of the basin; cup handle ≤ 50% retrace and ≤ 50% of the cup's width; graded-divergence lookback 120 bars, pivot window 3; failure-swing pivot window 3; two-level-filter touch band 0.5%; relative-strength lookback 50; key levels per side in the snapshot 3; recent-signal window 5 bars.
- Phase 6, interpretations: divergence `swings` counts successive divergent pivot pairs (1 single, 2 double, 3 triple), while one digest example calls three highs a triple; `retest` keys on the first close beyond the zone after `since`, `confirm_break` reports the latest one; the two-level filter freezes its trendline once armed and starts a new setup only after a terminal state; key-level tests cluster both pivot kinds within twice the ±1% half-width.
- Phase 6, not built: volume trend inside a consolidation (no module in the phase list names it).
- Phase 6, timing (BTCUSDT 1d, copy of the owner cache, 1,825 bars): `condition_snapshot` alone 19 ms (180 bars), 40 ms (365), 121 ms (730), 299 ms (1,825). `_analyze_symbol_response` warm with the upstream fetch stubbed: 6mo 24-33 ms, 2y 110-182 ms, 5y 314-377 ms; ETHUSDT, which also fetches the BTCUSDT benchmark, 26-115 ms. Live warm path through `DefaultMarketDataProvider` with Binance: 1.6-1.9 s per call, of which ~1.8 s is the Binance HTTP refetch of the forming daily bar on every call (pre-existing provider behaviour, unchanged); for a non-BTC symbol the benchmark adds a second such fetch.
- Phase 6, with `analyze_symbol`'s default 6mo lookback on 1d (≈180 bars), `stage` (SMA 210 plus slope window) and the SMA 200 ladder rung are None; they populate from a 2y lookback.
- Phase 0, runtime dependencies beyond yt-dlp and ffmpeg: `deno`, `yt-dlp-ejs`, `python-curl_cffi`, `whisper-cpp`, `ggml-vulkan` (all Arch official repos) and the whisper model file, all outside the repo.

### Close triggers

_(Facts for the architect's close review. No recommendations.)_

- **What shipped:** feature / removal / docs-chore-only
- **Public surface changed:** MCP tools, routes, SSE events, settings keys, skills (list them, or none)
- **Knowledge base:** manifest state counts, digest lesson-note and card counts, and the private-repo commits that hold them
- **Gate at the tip:** the commands run (`uv run pytest`, `ruff`, `mypy`, `pnpm` checks), exit codes, test counts
- **Outstanding `human` phases:** which, or none

## Followups (after this lands)

- Verdict journal: persist each `trade_plan` verdict and score it against the next N closed bars (process score vs outcome).
- Extend `stages.py` and `measured_move.py` to 4h once the 1d / 1w rules have been reviewed in use.
