"""Composed technical-condition snapshot (Plan 0018 phase 3, ADR-0023).

`condition_snapshot(bars, timeframe)` composes the phase-1 indicators and phase-2
patterns into a single trailing read: latest indicator values, a trend
classification (EMA stack + ADX, with an Ichimoku cloud veto per ADR-0067), a
momentum stance (RSI zone refined by MACD),
trailing support/resistance pivots plus the nearest clustered support/resistance
`Level` framing the last close (Plan 0051 phase 4), the candlestick hits on
the most recent bars, and the classical chart patterns still in play (Plan 0052
phase 3). Pure and trailing — every input is `bars[0..=last]`, so a snapshot
computed on a truncated series matches the full-series state as of the
truncation bar.

Reports **conditions only** — never buy/sell (the analyst non-negotiable); the
`ConditionSnapshot` model has no action field.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.bars import detect_bar_signals
from market_analyser.analysis.chart_patterns import (
    BREAKOUT_SCAN_MAX_BARS,
    detect_chart_patterns,
)
from market_analyser.analysis.divergence import (
    Oscillator,
    detect_divergences,
    graded_divergences,
)
from market_analyser.analysis.fibonacci import dominant_swing, fibonacci_retracement
from market_analyser.analysis.levels import key_levels, support_resistance_levels, swing_pivots
from market_analyser.analysis.ma_ladder import ma_ladder
from market_analyser.analysis.measured_move import enrich_pattern_hits
from market_analyser.analysis.patterns import detect_patterns
from market_analyser.analysis.relative_strength import relative_strength
from market_analyser.analysis.retest import false_breaks, retest
from market_analyser.analysis.squeeze import squeeze
from market_analyser.analysis.stages import stage
from market_analyser.analysis.structure import market_structure as compute_market_structure
from market_analyser.analysis.two_level_filter import two_level_filter
from market_analyser.analysis.types import (
    ChartPatternHit,
    ConditionSnapshot,
    Divergence,
    FalseBreak,
    KeyLevel,
    Level,
    MomentumStance,
    NearestFibLevel,
    Retest,
    Trend,
    TwoLevelFilter,
)
from market_analyser.analysis.volume import (
    accumulation_distribution,
    chaikin_money_flow,
    mfi,
    volume_summary,
)
from market_analyser.data.types import Bar

# --- Tunable classification thresholds -------------------------------------- #
EMA_SHORT = 20
EMA_LONG = 50
ADX_TREND_MIN = 20.0  # ADX below this -> no decisive trend (sideways)
# Ichimoku periods for the trend-classifier feed (ADR-0067) — classic defaults,
# matching `indicators.ichimoku`. The cloud sitting *under* the current bar is the
# spans computed `ICHIMOKU_DISPLACEMENT` bars ago (the trailing displaced read).
ICHIMOKU_DISPLACEMENT = 26
RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0
# Squeeze (ADR-0083). Band-width uses the same Bollinger config as the snapshot's
# bb_* fields (20, 2.0); the Keltner constants are the TTM convention (20-EMA,
# 20-ATR, 1.5x) — a convention we own and may re-tune, not a law.
BOLLINGER_PERIOD = 20
KELTNER_PERIOD = 20
KELTNER_ATR_PERIOD = 20
KELTNER_MULT = 1.5
RECENT_PATTERN_BARS = 5  # patterns on the last N bars are "recent"
# Divergences whose confirming bar is within the last N bars are "recent activity"
# (mirrors RECENT_PATTERN_BARS); detected across this oscillator set (Plan 0091).
RECENT_DIVERGENCE_BARS = 5
DIVERGENCE_OSCILLATORS: tuple[Oscillator, ...] = ("rsi", "macd_hist", "obv", "mfi")
# A classical chart pattern is "active" while its completing/confirming bar is
# within the detector's breakout scan horizon of the snapshot bar — the window
# in which a forming pattern can still confirm (Plan 0052, ADR-0048).
ACTIVE_PATTERN_BARS = BREAKOUT_SCAN_MAX_BARS
PERCENTILE_WINDOW = 90  # trailing window for rsi/atr percentile rank
SR_PIVOT_WINDOW = 3  # bars on each side of a confirmed swing pivot
SR_MAX_LEVELS = 5  # keep at most this many of the most recent levels per side
# Plan 0119: key levels reported per side of the close, and the window in which
# a signal bar (false break, bar signal, failure swing) counts as recent.
KEY_LEVELS_PER_SIDE = 3
RECENT_SIGNAL_BARS = 5
FIRST_TEST_MA_PERIODS = (50, 200)


def _last(series: Sequence[float | None]) -> float | None:
    for v in reversed(series):
        if v is not None:
            return v
    return None


def _percentile_rank(series: Sequence[float | None], window: int) -> float | None:
    """Trailing percentile rank (0..100) of the latest defined value among the most
    recent `window` defined values. Pure and trailing — no future bars."""

    defined = [v for v in series if v is not None]
    if not defined:
        return None
    sample = defined[-window:]
    latest = sample[-1]
    below_or_equal = sum(1 for v in sample if v <= latest)
    return 100.0 * below_or_equal / len(sample)


def _ema_adx_trend(closes: Sequence[float], adx_val: float | None) -> Trend:
    """The pre-0073 EMA-stack + ADX trend read (ADR-0023) — the base signal and
    Ichimoku's fallback when the cloud is undefined."""

    ema_s = _last(ind.ema(closes, EMA_SHORT))
    ema_l = _last(ind.ema(closes, EMA_LONG))
    close = closes[-1]
    strong = adx_val is not None and adx_val >= ADX_TREND_MIN
    if ema_s is not None and ema_l is not None:
        if strong and ema_s > ema_l and close >= ema_s:
            return Trend.UP
        if strong and ema_s < ema_l and close <= ema_s:
            return Trend.DOWN
        return Trend.SIDEWAYS
    if ema_s is not None and strong:
        if close > ema_s:
            return Trend.UP
        if close < ema_s:
            return Trend.DOWN
    return Trend.SIDEWAYS


def _ichimoku_regime(
    close: float,
    tenkan: float | None,
    kijun: float | None,
    cloud_a: float | None,
    cloud_b: float | None,
) -> str | None:
    """ADR-0067's Ichimoku regime from trailing, correctly-displaced values:
    ``bullish`` = close above the cloud **and** ``tenkan > kijun``; ``bearish`` =
    the mirror; ``neutral`` otherwise (price inside the cloud, or TK disagreeing
    with the cloud side). ``None`` when any component is undefined — the caller
    then keeps the pre-0073 EMA/ADX read unchanged.

    `cloud_a`/`cloud_b` are the spans computed `displacement` bars ago (the cloud
    under the current bar), never the values computed *at* this bar (which are
    projected into the future) — that displaced read is what keeps this trailing."""

    if tenkan is None or kijun is None or cloud_a is None or cloud_b is None:
        return None
    cloud_high = max(cloud_a, cloud_b)
    cloud_low = min(cloud_a, cloud_b)
    if close > cloud_high and tenkan > kijun:
        return "bullish"
    if close < cloud_low and tenkan < kijun:
        return "bearish"
    return "neutral"


def _classify_trend(
    closes: Sequence[float],
    adx_val: float | None,
    *,
    ichimoku_tenkan: float | None = None,
    ichimoku_kijun: float | None = None,
    cloud_a: float | None = None,
    cloud_b: float | None = None,
) -> Trend:
    """Compose the EMA/ADX trend with Ichimoku's conjunctive veto (ADR-0067).

    Ichimoku is a gate that can **veto, not manufacture**: an EMA-stack ``UP`` is
    kept only if Ichimoku is not bearish (else ``SIDEWAYS``); a ``DOWN`` only if
    Ichimoku is not bullish; a ``SIDEWAYS`` base stays ``SIDEWAYS`` regardless.
    When Ichimoku is undefined the result is the pre-0073 EMA/ADX read, unchanged."""

    base = _ema_adx_trend(closes, adx_val)
    regime = _ichimoku_regime(closes[-1], ichimoku_tenkan, ichimoku_kijun, cloud_a, cloud_b)
    if regime is None:
        return base
    if base is Trend.UP and regime == "bearish":
        return Trend.SIDEWAYS
    if base is Trend.DOWN and regime == "bullish":
        return Trend.SIDEWAYS
    return base


def _classify_momentum(rsi_val: float | None, macd_hist: float | None) -> MomentumStance:
    if rsi_val is None:
        return MomentumStance.NEUTRAL
    if rsi_val >= RSI_OVERBOUGHT:
        return MomentumStance.OVERBOUGHT
    if rsi_val <= RSI_OVERSOLD:
        return MomentumStance.OVERSOLD
    if macd_hist is not None and macd_hist > 0:
        return MomentumStance.BULLISH
    if macd_hist is not None and macd_hist < 0:
        return MomentumStance.BEARISH
    return MomentumStance.NEUTRAL


def _support_resistance(bars: Sequence[Bar]) -> dict[str, list[float]]:
    """Trailing swing-pivot levels, delegating to the public `swing_pivots`
    primitive (`analysis/levels.py`, Plan 0051). Only pivots with a full window
    on each side (all bars <= last) are confirmed, so the levels read only
    `bars[0..=last]` — no lookahead relative to the snapshot's as-of bar. Output
    is unchanged by the extraction: the most recent `SR_MAX_LEVELS` pivot prices
    per side, deduplicated and sorted ascending."""

    pivots = swing_pivots(bars, left=SR_PIVOT_WINDOW, right=SR_PIVOT_WINDOW)
    resistances = [p.price for p in pivots if p.kind == "high"]
    supports = [p.price for p in pivots if p.kind == "low"]
    recent_res = sorted(set(resistances[-SR_MAX_LEVELS:]))
    recent_sup = sorted(set(supports[-SR_MAX_LEVELS:]))
    return {"support": recent_sup, "resistance": recent_res}


def _nearest_key_levels(levels: Sequence[KeyLevel], close: float) -> list[KeyLevel]:
    """The key levels framing the close: up to `KEY_LEVELS_PER_SIDE` below it
    (nearest first by zone), every level whose zone holds it, and up to
    `KEY_LEVELS_PER_SIDE` above; returned in price order."""

    below = [lv for lv in levels if lv.zone.high < close][-KEY_LEVELS_PER_SIDE:]
    inside = [lv for lv in levels if lv.zone.low <= close <= lv.zone.high]
    above = [lv for lv in levels if lv.zone.low > close][:KEY_LEVELS_PER_SIDE]
    return [*below, *inside, *above]


def _level_retests(bars: Sequence[Bar], levels: Sequence[KeyLevel]) -> list[Retest]:
    """For each level price has left, the retest of the break that left it:
    up through a level now support, down through one now resistance. Searched
    from the level's first test so a break before the level existed is not
    read."""

    index_of = {b.event_ts: i for i, b in enumerate(bars)}
    out: list[Retest] = []
    for lv in levels:
        if lv.role == "inside":
            continue
        since = index_of.get(lv.test_ts[0], 0)
        read = retest(bars, lv.zone, "up" if lv.role == "support" else "down", since)
        if read is not None:
            out.append(read)
    return out


def _recent_false_breaks(bars: Sequence[Bar], levels: Sequence[KeyLevel]) -> list[FalseBreak]:
    cutoff = len(bars) - RECENT_SIGNAL_BARS
    hits = [
        fb for lv in levels for fb in false_breaks(bars, lv.zone) if fb.recapture_index >= cutoff
    ]
    hits.sort(key=lambda fb: (fb.recapture_index, fb.kind, fb.zone.level))
    return hits


def _two_level_filters(bars: Sequence[Bar]) -> list[TwoLevelFilter]:
    reads = (two_level_filter(bars, "bullish"), two_level_filter(bars, "bearish"))
    return [r for r in reads if r is not None]


def _active_patterns(bars: Sequence[Bar]) -> list[ChartPatternHit]:
    """Classical chart patterns still in play at the snapshot bar (Plan 0052):
    hits whose completing/confirming `bar_index` falls within the trailing
    `ACTIVE_PATTERN_BARS` window, reduced to the latest-state hit per formation
    (a formation's `confirmed` hit supersedes its earlier `forming` one). A
    `forming` hit can later vanish when the window slides past or a pivot
    invalidates it — correct trailing behavior (ADR-0048), read as provisional.
    Order is the detector's deterministic `(bar_index, pattern, state)`."""

    cutoff = len(bars) - 1 - ACTIVE_PATTERN_BARS
    recent = [h for h in detect_chart_patterns(bars) if h.bar_index >= cutoff]
    latest: dict[tuple[str, tuple[tuple[datetime, float], ...]], ChartPatternHit] = {}
    order: list[tuple[str, tuple[tuple[datetime, float], ...]]] = []
    for hit in recent:
        key = (hit.pattern, tuple((p.ts, p.price) for p in hit.pivots))
        if key not in latest:
            order.append(key)
        # Detector order is bar_index-ascending with forming before confirmed,
        # so the last hit per formation is its latest state.
        latest[key] = hit
    return [latest[key] for key in order]


def _recent_divergences(bars: Sequence[Bar]) -> list[Divergence]:
    """Price↔oscillator divergences confirmed within the trailing recent-activity
    window, across the oscillator set (Plan 0091). Each `detect_divergences` run is
    trailing; keeping only hits whose confirming `bar_index` is recent mirrors
    `recent_patterns`' recency filter. Ordered by `(bar_index, oscillator, kind)`."""

    cutoff = len(bars) - RECENT_DIVERGENCE_BARS
    hits: list[Divergence] = []
    for oscillator in DIVERGENCE_OSCILLATORS:
        hits.extend(d for d in detect_divergences(bars, oscillator) if d.bar_index >= cutoff)
    hits.sort(key=lambda d: (d.bar_index, d.oscillator, d.kind))
    return hits


def _nearest_fib_level(bars: Sequence[Bar], close: float) -> NearestFibLevel | None:
    """The dominant-swing retracement level nearest the last close, or ``None`` when
    there is no dominant swing to anchor to (Plan 0092). Auto-anchors via
    `dominant_swing` (confirmed pivots only, so trailing) and picks the level with
    the smallest absolute distance to `close` — ties break toward the lower ratio
    (dict insertion order)."""

    swing = dominant_swing(bars)
    if swing is None:
        return None
    grid = fibonacci_retracement(*swing)
    ratio, price = min(grid.levels.items(), key=lambda kv: abs(kv[1] - close))
    return NearestFibLevel(ratio=ratio, price=price, direction=grid.direction)


def _nearest_levels(levels: Sequence[Level], close: float) -> tuple[Level | None, Level | None]:
    """The clustered level framing the last close on each side (Plan 0051 phase 4):
    nearest support at-or-below `close` and nearest resistance at-or-above it.
    A level on the wrong side of the close (a support left above it after a
    breakdown, a resistance left below after a breakout) is not "nearest" — it
    is excluded, yielding ``None`` rather than a misleading frame."""

    supports = [lv for lv in levels if lv.role == "support" and lv.price <= close]
    resistances = [lv for lv in levels if lv.role == "resistance" and lv.price >= close]
    nearest_support = max(supports, key=lambda lv: lv.price, default=None)
    nearest_resistance = min(resistances, key=lambda lv: lv.price, default=None)
    return nearest_support, nearest_resistance


def condition_snapshot(
    bars: Sequence[Bar],
    timeframe: str,
    benchmark: tuple[str, Sequence[Bar]] | None = None,
) -> ConditionSnapshot:
    """Compose indicators + patterns into a single trailing condition read.

    Requires at least one bar. `symbol`/`as_of` are taken from the last bar.
    `benchmark` is the `(symbol, bars)` relative strength is read against (BTC
    on the same timeframe); without it `relative_strength` is ``None``.
    """

    if not bars:
        raise ValueError("condition_snapshot requires at least one bar")
    closes = [b.close for b in bars]

    rsi_series = ind.rsi(closes, 14)
    macd_series = ind.macd(closes)
    boll_series = ind.bollinger(closes, BOLLINGER_PERIOD)
    bandwidth_series = ind.bollinger_bandwidth(closes, BOLLINGER_PERIOD)
    kc_series = ind.keltner(bars, KELTNER_PERIOD, KELTNER_ATR_PERIOD, KELTNER_MULT)
    atr_series = ind.atr(bars, 14)
    adx_series = ind.adx(bars, 14)
    st_series = ind.supertrend(bars, 10)
    ichimoku_series = ind.ichimoku(bars)

    # Plan 0091 oscillators + money-flow: reported latest values (facts), not a
    # re-vote — the `momentum` stance stays RSI-zone + MACD (ADR-0023).
    stoch_series = ind.stochastic(bars)
    stoch_rsi_series = ind.stochastic_rsi(closes)
    cci_series = ind.cci(bars)
    williams_series = ind.williams_r(bars)
    roc_series = ind.roc(closes)
    mfi_series = mfi(bars)
    ad_series = accumulation_distribution(bars)
    cmf_series = chaikin_money_flow(bars)
    last_stoch = next((v for v in reversed(stoch_series) if v is not None), None)

    rsi_val = _last(rsi_series)
    atr_val = _last(atr_series)
    last_macd = next((v for v in reversed(macd_series) if v is not None), None)
    last_boll = next((v for v in reversed(boll_series) if v is not None), None)
    last_adx = next((v for v in reversed(adx_series) if v is not None), None)
    last_st = next((v for v in reversed(st_series) if v is not None), None)
    # Ichimoku has no interior gaps, so the last element is the current bar's
    # reading (or None if < span_b bars). Tenkan/Kijun are read at the current
    # bar `i`; the cloud *under* bar `i` is the spans computed `displacement`
    # bars ago — `ichimoku_series[i - displacement]` (ADR-0067's trailing read).
    last_ichi = ichimoku_series[-1]
    _cloud_idx = len(bars) - 1 - ICHIMOKU_DISPLACEMENT
    cloud_ichi = ichimoku_series[_cloud_idx] if _cloud_idx >= 0 else None

    last_kc = next((v for v in reversed(kc_series) if v is not None), None)

    bb_pct_b: float | None = None
    if last_boll is not None and last_boll.upper != last_boll.lower:
        bb_pct_b = (closes[-1] - last_boll.lower) / (last_boll.upper - last_boll.lower)

    # TTM squeeze: the Bollinger band sitting *inside* the Keltner channel on the
    # latest bar (ADR-0083). Both indicators are gap-free to the series end, so
    # `last_boll`/`last_kc` are the current bar's values (or None on too-few bars,
    # yielding an honest None rather than a forced 0.0). Categorical-as-float,
    # matching the `supertrend_direction` precedent.
    squeeze_on: float | None = None
    if last_boll is not None and last_kc is not None:
        inside = last_boll.upper <= last_kc.upper and last_boll.lower >= last_kc.lower
        squeeze_on = 1.0 if inside else 0.0

    indicator_values: dict[str, float | None] = {
        "rsi": rsi_val,
        "rsi_pct90": _percentile_rank(rsi_series, PERCENTILE_WINDOW),
        "macd": last_macd.macd if last_macd else None,
        "macd_signal": last_macd.signal if last_macd else None,
        "macd_hist": last_macd.histogram if last_macd else None,
        "bb_upper": last_boll.upper if last_boll else None,
        "bb_middle": last_boll.middle if last_boll else None,
        "bb_lower": last_boll.lower if last_boll else None,
        "bb_pct_b": bb_pct_b,
        "bb_width": _last(bandwidth_series),
        "bb_width_pct90": _percentile_rank(bandwidth_series, PERCENTILE_WINDOW),
        "squeeze_on": squeeze_on,
        "atr": atr_val,
        "atr_pct90": _percentile_rank(atr_series, PERCENTILE_WINDOW),
        "adx": last_adx.adx if last_adx else None,
        "plus_di": last_adx.plus_di if last_adx else None,
        "minus_di": last_adx.minus_di if last_adx else None,
        "supertrend": last_st.value if last_st else None,
        "supertrend_direction": float(last_st.direction) if last_st else None,
        "ichimoku_tenkan": last_ichi.tenkan if last_ichi else None,
        "ichimoku_kijun": last_ichi.kijun if last_ichi else None,
        # The cloud sitting under the current bar (displaced spans, ADR-0067).
        "ichimoku_cloud_a": cloud_ichi.senkou_a if cloud_ichi else None,
        "ichimoku_cloud_b": cloud_ichi.senkou_b if cloud_ichi else None,
    }

    volume = volume_summary(bars)
    indicator_values.update(
        {
            "volume": volume.latest_volume,
            "vol_sma20": volume.volume_sma,
            "rel_volume": volume.relative_volume,
            "vol_pct90": volume.volume_percentile,
            "obv": volume.obv,
            "obv_slope": volume.obv_slope,
            "vwap": volume.vwap,
        }
    )

    # Plan 0091 oscillator + money-flow latest values (reported facts, ADR-0023).
    indicator_values.update(
        {
            "stoch_k": last_stoch.k if last_stoch else None,
            "stoch_d": last_stoch.d if last_stoch else None,
            "stoch_rsi": _last(stoch_rsi_series),
            "cci": _last(cci_series),
            "williams_r": _last(williams_series),
            "roc": _last(roc_series),
            "mfi": _last(mfi_series),
            "ad_line": _last(ad_series),
            "cmf": _last(cmf_series),
        }
    )

    trend = _classify_trend(
        closes,
        indicator_values["adx"],
        ichimoku_tenkan=indicator_values["ichimoku_tenkan"],
        ichimoku_kijun=indicator_values["ichimoku_kijun"],
        cloud_a=indicator_values["ichimoku_cloud_a"],
        cloud_b=indicator_values["ichimoku_cloud_b"],
    )
    momentum = _classify_momentum(rsi_val, indicator_values["macd_hist"])

    recent_cutoff = len(bars) - RECENT_PATTERN_BARS
    recent_patterns = [h for h in detect_patterns(bars) if h.bar_index >= recent_cutoff]

    nearest_support, nearest_resistance = _nearest_levels(
        support_resistance_levels(bars), closes[-1]
    )

    all_key_levels = key_levels(bars)
    framing_levels = _nearest_key_levels(all_key_levels, closes[-1])
    recent_cutoff_signal = len(bars) - RECENT_SIGNAL_BARS
    crosses = ind.ma_crosses(bars)
    first_tests = [ind.first_ma_test(bars, period) for period in FIRST_TEST_MA_PERIODS]

    return ConditionSnapshot(
        symbol=bars[-1].symbol,
        timeframe=timeframe,
        as_of=bars[-1].event_ts,
        trend=trend,
        momentum=momentum,
        volume_stance=volume.stance,
        indicators=indicator_values,
        support_resistance=_support_resistance(bars),
        nearest_support=nearest_support,
        nearest_resistance=nearest_resistance,
        recent_patterns=recent_patterns,
        active_patterns=enrich_pattern_hits(_active_patterns(bars), bars, all_key_levels),
        recent_divergences=_recent_divergences(bars),
        # ADR-0084: a second, distinct trend read reported BESIDE `trend`, never
        # merged into it — the `trend` field above is computed exactly as before.
        market_structure=compute_market_structure(bars),
        nearest_fib_level=_nearest_fib_level(bars, closes[-1]),
        stage=stage(bars, timeframe),
        ma_ladder=ma_ladder(bars),
        key_levels=framing_levels,
        retests=_level_retests(bars, framing_levels),
        false_breaks=_recent_false_breaks(bars, framing_levels),
        two_level_filters=_two_level_filters(bars),
        squeeze=squeeze(bars),
        bar_signals=[s for s in detect_bar_signals(bars) if s.bar_index >= recent_cutoff_signal],
        graded_divergences=[*graded_divergences(bars, "obv"), *graded_divergences(bars, "rsi")],
        failure_swings=[
            f for f in ind.rsi_failure_swings(bars) if f.bar_index >= recent_cutoff_signal
        ],
        last_ma_cross=crosses[-1] if crosses else None,
        first_ma_tests=[t for t in first_tests if t is not None],
        relative_strength=(
            relative_strength(bars, benchmark[1], benchmark[0]) if benchmark is not None else None
        ),
    )


__all__ = ["condition_snapshot"]
