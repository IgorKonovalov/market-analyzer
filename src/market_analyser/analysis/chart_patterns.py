"""Classical chart-pattern detection (Plan 0052, ADR-0048).

`detect_chart_patterns(bars)` recognises multi-pivot formations over the shared
`swing_pivots` primitive (`analysis/levels.py`, Plan 0051), with two recognition
models and a strictly-trailing two-state lifecycle:

- *Pivot-matched* — head & shoulders, inverse head & shoulders, double top,
  double bottom: geometric relations among an ordered run of consecutive
  confirmed pivots (relative extremum heights, a symmetry tolerance, a neckline
  through the intervening troughs/peaks).
- *Trendline-fit* — ascending / descending / symmetrical triangle, rising /
  falling wedge: connect-the-extremes — an upper line through the two highest
  recent swing highs and a lower line through the two lowest recent swing lows,
  classified by the two line slopes and their convergence. The lines always sit
  on prices the market truly touched (ADR-0048 rejected regression fits).

Lifecycle (the event semantics that make the no-lookahead invariant exact):
the detector emits a `forming` hit at the bar where a formation's geometry
first completes — the bar at which its last defining pivot confirms, i.e.
`pivot.bar_index + PIVOT_RIGHT` — and a `confirmed` hit at the first later bar
whose close breaks the neckline / breakout trendline by `BREAKOUT_ATR_MULT *
ATR`. Both events are facts about `bars[0..=bar_index]` only, so a hit
reported at bar `i` is byte-identical when the series is truncated to
`bars[0..=i]` — the truncation-invariance test pins this per pattern. A
formation whose close never breaks (or that invalidates first) simply never
yields a `confirmed` hit.

Every threshold is a named module constant (the candlestick-detector stance:
tests assert internal consistency against these constants, not agreement with
any external library). Pure, trailing, deterministic, no pandas/numpy
(ADR-0023). Hits are derived and never persisted (ADR-0048).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from market_analyser.analysis.indicators import atr, ema
from market_analyser.analysis.levels import swing_pivots
from market_analyser.analysis.measured_move import measured_move
from market_analyser.analysis.types import (
    ChartPatternHit,
    Direction,
    LineSeg,
    PatternState,
    Pivot,
    PivotPoint,
)
from market_analyser.data.types import Bar

# --- Pivot extraction --------------------------------------------------------- #
# Wings of the confirmed-swing-pivot window (the shared Plan 0051 primitive).
# A pivot printing at bar j is first knowable at bar j + PIVOT_RIGHT.
PIVOT_LEFT = 3
PIVOT_RIGHT = 3

# --- Formation width ---------------------------------------------------------- #
# Bars between the first and last defining pivot. Too narrow is noise, too wide
# is two unrelated swings, not one formation.
PATTERN_MIN_WIDTH_BARS = 10
PATTERN_MAX_WIDTH_BARS = 120

# --- Breakout confirmation (ADR-0048's k * ATR rule) --------------------------- #
ATR_PERIOD = 14
BREAKOUT_ATR_MULT = 0.5  # k: close must clear the line by k * ATR to confirm
# A formation whose break has not come within this many bars of its completion
# bar is stale — stop scanning (it can still be reported `forming`).
BREAKOUT_SCAN_MAX_BARS = 60

# --- Pivot-matched tolerances -------------------------------------------------- #
# Shoulders within this fraction of the head price of each other.
HS_SHOULDER_SYMMETRY_TOL = 0.05
# The two neckline anchors (troughs for H&S, peaks for inverse) within this
# fraction of their mean of each other.
NECKLINE_FLATNESS_TOL = 0.05
# The two tops/bottoms of a double within this fraction of their mean.
DOUBLE_MATCH_TOL = 0.02
# The middle pullback must retrace at least this fraction off the extremes —
# otherwise two nearby pivots with a shallow dip are not a "double" anything.
DOUBLE_PULLBACK_MIN_PCT = 0.01

# --- Trendline-fit tolerances --------------------------------------------------- #
# Pivots older than this many bars before the evaluation bar are out of the
# connect-the-extremes window.
TRENDLINE_WINDOW_BARS = 60
# Slopes are price-relative per bar: (p2 - p1) / (x2 - x1) / mean(p1, p2).
# A line is "flat" below FLAT_SLOPE_TOL_PER_BAR and "trending" above
# MIN_TREND_SLOPE_PER_BAR; the dead zone between them classifies as neither
# (deliberate — it suppresses marginal triangles).
FLAT_SLOPE_TOL_PER_BAR = 0.0005
MIN_TREND_SLOPE_PER_BAR = 0.002
# Lines converge when the relative gap shrinks by at least this much per bar
# (lower slope minus upper slope).
TRENDLINE_CONVERGENCE_MIN = 0.0005
# Convergence rate at (or above) which a converging pattern's strength is 1.0.
TRENDLINE_STRENGTH_CONVERGENCE_REF = 0.005
# --- Envelope anchor selection (ADR-0078) -------------------------------------- #
# A boundary line is anchored on the pivot pair that best forms the converging
# envelope: the line other same-kind pivots sit at-or-inside (highs at/below the
# upper line, lows at/above the lower line). A pivot within this price-relative
# band of the line is a "touch"; one past it on the wrong side is an "outlier".
# We pick the pair maximising touches while tolerating up to a bounded fraction
# of outliers, so a single spike pivot no longer drags the boundary into a "V".
# Real pivots, no regression — ADR-0048's core stands.
TRENDLINE_ENVELOPE_TOUCH_BAND = 0.005  # within 0.5% of the line counts as a touch
TRENDLINE_ENVELOPE_MAX_OUTLIER_FRAC = 0.34  # up to this fraction may sit outside

# --- Plan 0119 pattern families ----------------------------------------------- #
# Defaults from the reviewed parameter table; the rest are ours, marked so.
PRIOR_TREND_BARS = 20  # prior trend before a pattern: >= 20 bars
BROADENING_MIN_TOUCHES = 5  # across both lines
RIGHT_ANGLED_FLAT_TOUCHES = 4  # on the flat side
FLAG_MAX_POLE_FRACTION = 0.5  # the flag lasts at most half the pole
FLAG_MAX_RETRACE = 0.5  # ours: a flag holds the upper half of its pole
HIGH_TIGHT_MAX_RETRACE = 1.0 / 3.0  # high and tight: the top third of the pole
HIGH_TIGHT_EMA = 8  # high and tight: the EMA 8 is not broken
FLAG_POLE_LOOKBACK = 30  # ours: bars searched back from the pole top for its start
FLAG_POLE_MIN_ATR = 4.0  # ours: the pole spans at least 4 ATR
# ours: the pole moves at least 1 ATR a bar, ATR read at the pole's origin so
# the pole's own bars do not inflate it. An ordinary swing leg is slower.
FLAG_POLE_MIN_RATE_ATR = 1.0
ROUNDING_RIM_TOL = 0.05  # ours: the two rims within 5% of each other
ROUNDING_MIN_DEPTH_ATR = 3.0  # ours: the basin at least 3 ATR deep
ROUNDING_FLOOR_BAND = 0.25  # ours: the floor is the bottom quarter of the depth
# ours: >= 40% of the basin's bars sit on the floor. A straight V puts 25% of
# its bars in the bottom quarter, so the bar is set well above that: a U.
ROUNDING_FLOOR_FRACTION = 0.4
HANDLE_MAX_RETRACE = 0.5  # ours: the handle stays in the cup's upper half
HANDLE_MAX_CUP_FRACTION = 0.5  # ours: the handle lasts at most half the cup

_PIVOT_MATCHED_PATTERNS = (
    "head_shoulders",
    "inverse_head_shoulders",
    "double_top",
    "double_bottom",
    "triple_top",
    "triple_bottom",
)
_TRENDLINE_PATTERNS = (
    "ascending_triangle",
    "descending_triangle",
    "symmetrical_triangle",
    "rising_wedge",
    "falling_wedge",
    "rectangle",
    "rising_channel",
    "falling_channel",
    "broadening",
    "right_angled_broadening_ascending",
    "right_angled_broadening_descending",
)
_BASIN_PATTERNS = ("rounding_bottom", "rounding_top", "cup_and_handle")
_POLE_PATTERNS = ("bull_flag", "bear_flag", "bull_pennant", "bear_pennant", "high_and_tight")
CHART_PATTERNS: tuple[str, ...] = (
    _PIVOT_MATCHED_PATTERNS + _TRENDLINE_PATTERNS + _BASIN_PATTERNS + _POLE_PATTERNS
)

# Patterns whose confirmed hit draws a measured-move projection (ADR-0078): the
# trendline family + every pivot-matched pattern. The projection is a vertical
# segment from the broken line (the neckline for H&S / doubles) to the target —
# see `_projection_line`.
_PROJECTION_PATTERNS: tuple[str, ...] = CHART_PATTERNS

_STATE_ORDER: dict[str, int] = {"forming": 0, "confirmed": 1}


def _point(pivot: Pivot) -> PivotPoint:
    return PivotPoint(ts=pivot.ts, price=pivot.price)


def _line_value(x1: int, p1: float, x2: int, p2: float, x: int) -> float:
    """Price of the line through `(x1, p1)`-`(x2, p2)` at bar `x` (bar-index
    interpolation/extrapolation — deterministic, no timestamp arithmetic)."""

    return p1 + (p2 - p1) * (x - x1) / (x2 - x1)


def _rel_slope(x1: int, p1: float, x2: int, p2: float) -> float:
    """Price-relative slope per bar of the line through the two anchors."""

    return (p2 - p1) / (x2 - x1) / ((p1 + p2) / 2.0)


@dataclass(frozen=True)
class _Formation:
    """One recognised formation, pre-lifecycle.

    `completion_bar` is the bar at which the last defining pivot confirms (the
    `forming` hit's bar_index). The breakout line is `(break_x1, break_p1)`-
    `(break_x2, break_p2)`; `break_direction` is which way a confirming close
    must clear it (`+1` above, `-1` below; `0` for a symmetrical triangle,
    which confirms on either bounding line). `invalidate_level`/`_direction`
    optionally name a close level beyond which the formation is dead (e.g. a
    close above the head of a head & shoulders).
    """

    pattern: str
    direction: Direction
    completion_bar: int
    pivots: tuple[Pivot, ...]
    lines: tuple[LineSeg, ...]
    strength: float
    # Breakout line in bar-index space.
    break_x1: int
    break_p1: float
    break_x2: int
    break_p2: float
    break_direction: int  # +1 close above, -1 close below, 0 either bounding line
    # Measured-move height (added/subtracted from the broken line at the hit bar).
    measured_height: float
    # Optional hard invalidation: a close beyond this level kills the formation.
    invalidate_level: float | None = None
    invalidate_direction: int = 0  # +1 close above invalidates, -1 close below
    # Symmetrical triangle only: the second bounding line.
    alt_x1: int = 0
    alt_p1: float = 0.0
    alt_x2: int = 0
    alt_p2: float = 0.0
    # Plan 0119: the horizontal level whose close confirms each side, the level
    # whose close kills that side's read, the measured-move basis and how long
    # the formation may wait for its break.
    trigger_up: float | None = None
    trigger_down: float | None = None
    invalidation_up: float | None = None
    invalidation_down: float | None = None
    measure_basis: Literal["height", "pole"] = "height"
    scan_max_bars: int = BREAKOUT_SCAN_MAX_BARS


def _width_ok(first: Pivot, last: Pivot) -> bool:
    width = last.bar_index - first.bar_index
    return PATTERN_MIN_WIDTH_BARS <= width <= PATTERN_MAX_WIDTH_BARS


# --------------------------------------------------------------------------- #
# Pivot-matched family                                                          #
# --------------------------------------------------------------------------- #


def _match_head_shoulders(run: Sequence[Pivot], inverse: bool) -> _Formation | None:
    """A consecutive pivot run [extreme, counter, extreme, counter, extreme]:
    shoulders within the symmetry tolerance, head beyond both, neckline through
    the two intervening counter-pivots (within the flatness tolerance)."""

    ls, t1, head, t2, rs = run
    sign = -1.0 if inverse else 1.0  # inverse mirrors every comparison
    if not _width_ok(ls, rs):
        return None
    # Head strictly beyond both shoulders.
    if not (sign * head.price > sign * ls.price and sign * head.price > sign * rs.price):
        return None
    symmetry = abs(ls.price - rs.price) / abs(head.price)
    if symmetry > HS_SHOULDER_SYMMETRY_TOL:
        return None
    neckline_mean = (t1.price + t2.price) / 2.0
    if abs(t1.price - t2.price) / abs(neckline_mean) > NECKLINE_FLATNESS_TOL:
        return None

    head_height = abs(
        head.price - _line_value(t1.bar_index, t1.price, t2.bar_index, t2.price, head.bar_index)
    )
    return _Formation(
        pattern="inverse_head_shoulders" if inverse else "head_shoulders",
        direction="bullish" if inverse else "bearish",
        completion_bar=rs.bar_index + PIVOT_RIGHT,
        pivots=(ls, t1, head, t2, rs),
        lines=(LineSeg(start=_point(t1), end=_point(t2), role="neckline"),),
        strength=1.0 - symmetry / HS_SHOULDER_SYMMETRY_TOL,
        break_x1=t1.bar_index,
        break_p1=t1.price,
        break_x2=t2.bar_index,
        break_p2=t2.price,
        break_direction=1 if inverse else -1,
        measured_height=head_height,
        invalidate_level=head.price,
        invalidate_direction=-1 if inverse else 1,
        trigger_up=max(t1.price, t2.price) if inverse else None,
        trigger_down=None if inverse else min(t1.price, t2.price),
        invalidation_up=head.price if inverse else None,
        invalidation_down=None if inverse else head.price,
    )


def _match_double(run: Sequence[Pivot], bottom: bool) -> _Formation | None:
    """A consecutive pivot run [extreme, counter, extreme]: the two extremes
    within the match tolerance, the middle pullback deep enough, the neckline
    horizontal at the pullback pivot's price."""

    e1, mid, e2 = run
    sign = -1.0 if bottom else 1.0
    if not _width_ok(e1, e2):
        return None
    extreme_mean = (e1.price + e2.price) / 2.0
    mismatch = abs(e1.price - e2.price) / abs(extreme_mean)
    if mismatch > DOUBLE_MATCH_TOL:
        return None
    # Pullback depth: the middle pivot must sit beyond the nearer extreme by
    # the minimum retrace fraction.
    nearer = min(e1.price, e2.price) if not bottom else max(e1.price, e2.price)
    pullback = sign * (nearer - mid.price) / abs(nearer)
    if pullback < DOUBLE_PULLBACK_MIN_PCT:
        return None

    height = abs(extreme_mean - mid.price)
    neck_start = PivotPoint(ts=e1.ts, price=mid.price)
    neck_end = PivotPoint(ts=e2.ts, price=mid.price)
    return _Formation(
        pattern="double_bottom" if bottom else "double_top",
        direction="bullish" if bottom else "bearish",
        completion_bar=e2.bar_index + PIVOT_RIGHT,
        pivots=(e1, mid, e2),
        # Neckline through the middle pivot + a horizontal base through the two
        # matching extremes (the two troughs / peaks) — the double's two lines
        # (ADR-0078). Neckline stays index 0; the base rides on the real pivots.
        lines=(
            LineSeg(start=neck_start, end=neck_end, role="neckline"),
            LineSeg(start=_point(e1), end=_point(e2), role="base"),
        ),
        strength=1.0 - mismatch / DOUBLE_MATCH_TOL,
        break_x1=e1.bar_index,
        break_p1=mid.price,
        break_x2=e2.bar_index,
        break_p2=mid.price,
        break_direction=1 if bottom else -1,
        measured_height=height,
        invalidate_level=min(e1.price, e2.price) if bottom else max(e1.price, e2.price),
        invalidate_direction=-1 if bottom else 1,
        trigger_up=mid.price if bottom else None,
        trigger_down=None if bottom else mid.price,
        invalidation_up=min(e1.price, e2.price) if bottom else None,
        invalidation_down=None if bottom else max(e1.price, e2.price),
    )


def _match_triple(run: Sequence[Pivot], bottom: bool) -> _Formation | None:
    """A consecutive pivot run [extreme, counter, extreme, counter, extreme]:
    the three extremes within the match tolerance of their mean, each counter
    pivot a real pullback. The trigger is horizontal: the lower of the two
    troughs for a top, the higher of the two peaks for a bottom."""

    e1, c1, e2, c2, e3 = run
    sign = -1.0 if bottom else 1.0
    if not _width_ok(e1, e3):
        return None
    extremes = (e1.price, e2.price, e3.price)
    mean = sum(extremes) / 3.0
    mismatch = max(abs(e - mean) for e in extremes) / abs(mean)
    if mismatch > DOUBLE_MATCH_TOL:
        return None
    nearer = min(extremes) if not bottom else max(extremes)
    for counter in (c1, c2):
        if sign * (nearer - counter.price) / abs(nearer) < DOUBLE_PULLBACK_MIN_PCT:
            return None
    trigger = max(c1.price, c2.price) if bottom else min(c1.price, c2.price)
    invalidation = min(extremes) if bottom else max(extremes)
    return _Formation(
        pattern="triple_bottom" if bottom else "triple_top",
        direction="bullish" if bottom else "bearish",
        completion_bar=e3.bar_index + PIVOT_RIGHT,
        pivots=(e1, c1, e2, c2, e3),
        lines=(
            LineSeg(
                start=PivotPoint(ts=e1.ts, price=trigger),
                end=PivotPoint(ts=e3.ts, price=trigger),
                role="neckline",
            ),
            LineSeg(start=_point(e1), end=_point(e3), role="base"),
        ),
        strength=1.0 - mismatch / DOUBLE_MATCH_TOL,
        break_x1=e1.bar_index,
        break_p1=trigger,
        break_x2=e3.bar_index,
        break_p2=trigger,
        break_direction=1 if bottom else -1,
        measured_height=abs(mean - trigger),
        invalidate_level=invalidation,
        invalidate_direction=-1 if bottom else 1,
        trigger_up=trigger if bottom else None,
        trigger_down=None if bottom else trigger,
        invalidation_up=invalidation if bottom else None,
        invalidation_down=None if bottom else invalidation,
    )


def _pivot_matched_formations(pivots: Sequence[Pivot]) -> list[_Formation]:
    formations: list[_Formation] = []
    for i in range(len(pivots) - 2):
        triple = pivots[i : i + 3]
        kinds = tuple(p.kind for p in triple)
        if kinds == ("high", "low", "high"):
            if (m := _match_double(triple, bottom=False)) is not None:
                formations.append(m)
        elif (
            kinds == ("low", "high", "low")
            and (m := _match_double(triple, bottom=True)) is not None
        ):
            formations.append(m)
    for i in range(len(pivots) - 4):
        run = pivots[i : i + 5]
        kinds = tuple(p.kind for p in run)
        if kinds == ("high", "low", "high", "low", "high"):
            if (m := _match_head_shoulders(run, inverse=False)) is not None:
                formations.append(m)
            if (m := _match_triple(run, bottom=False)) is not None:
                formations.append(m)
        elif kinds == ("low", "high", "low", "high", "low"):
            if (m := _match_head_shoulders(run, inverse=True)) is not None:
                formations.append(m)
            if (m := _match_triple(run, bottom=True)) is not None:
                formations.append(m)
    return formations


# --------------------------------------------------------------------------- #
# Trendline-fit family (connect-the-extremes)                                   #
# --------------------------------------------------------------------------- #


def _classify_trendlines(upper_rel: float, lower_rel: float) -> tuple[str, Direction, int] | None:
    """Classify the two bounding lines by slope: returns
    `(pattern, forming_direction, break_direction)` or None when the slope
    combination matches no pattern (incl. the flat/trending dead zone)."""

    def _flat(rel: float) -> bool:
        return abs(rel) <= FLAT_SLOPE_TOL_PER_BAR

    def _rising(rel: float) -> bool:
        return rel >= MIN_TREND_SLOPE_PER_BAR

    def _falling(rel: float) -> bool:
        return rel <= -MIN_TREND_SLOPE_PER_BAR

    converging = (lower_rel - upper_rel) >= TRENDLINE_CONVERGENCE_MIN
    parallel = abs(lower_rel - upper_rel) < TRENDLINE_CONVERGENCE_MIN
    if _flat(upper_rel) and _rising(lower_rel):
        return ("ascending_triangle", "bullish", 1)
    if _flat(lower_rel) and _falling(upper_rel):
        return ("descending_triangle", "bearish", -1)
    if _falling(upper_rel) and _rising(lower_rel):
        return ("symmetrical_triangle", "neutral", 0)
    if _rising(upper_rel) and _rising(lower_rel) and converging:
        return ("rising_wedge", "bearish", -1)
    if _falling(upper_rel) and _falling(lower_rel) and converging:
        return ("falling_wedge", "bullish", 1)
    # Plan 0119 additions: both-sided shapes, read neutral until a side breaks
    # (a rectangle takes its forming direction from the prior trend).
    if _flat(upper_rel) and _flat(lower_rel):
        return ("rectangle", "neutral", 0)
    if _rising(upper_rel) and _rising(lower_rel) and parallel:
        return ("rising_channel", "neutral", 0)
    if _falling(upper_rel) and _falling(lower_rel) and parallel:
        return ("falling_channel", "neutral", 0)
    if _rising(upper_rel) and _falling(lower_rel):
        return ("broadening", "neutral", 0)
    if _flat(lower_rel) and _rising(upper_rel):
        return ("right_angled_broadening_ascending", "neutral", 0)
    if _flat(upper_rel) and _falling(lower_rel):
        return ("right_angled_broadening_descending", "neutral", 0)
    return None


def _trendline_strength(pattern: str, upper_rel: float, lower_rel: float) -> float:
    """0..1 relative conviction: flat-line quality for the flat-side triangles,
    convergence rate (capped at the reference) for the converging shapes."""

    if pattern in ("ascending_triangle", "right_angled_broadening_descending"):
        return 1.0 - abs(upper_rel) / FLAT_SLOPE_TOL_PER_BAR
    if pattern in ("descending_triangle", "right_angled_broadening_ascending"):
        return 1.0 - abs(lower_rel) / FLAT_SLOPE_TOL_PER_BAR
    if pattern == "rectangle":
        return 1.0 - max(abs(upper_rel), abs(lower_rel)) / FLAT_SLOPE_TOL_PER_BAR
    if pattern in ("rising_channel", "falling_channel"):
        return 1.0 - abs(lower_rel - upper_rel) / TRENDLINE_CONVERGENCE_MIN
    if pattern == "broadening":
        return min(1.0, (upper_rel - lower_rel) / TRENDLINE_STRENGTH_CONVERGENCE_REF)
    return min(1.0, (lower_rel - upper_rel) / TRENDLINE_STRENGTH_CONVERGENCE_REF)


def _envelope_pair(same_kind: Sequence[Pivot], side: str) -> tuple[Pivot, Pivot] | None:
    """Pick the boundary anchors for one side by the converging-envelope rule
    (ADR-0078). `side` is ``"upper"`` (other highs should sit at/below the line)
    or ``"lower"`` (other lows at/above). Among all pivot pairs, choose the one
    whose line maximises touches (pivots within the band) while keeping at most a
    bounded fraction of outliers on the wrong side — so a lone spike pivot is
    tolerated as an outlier instead of anchoring the line. Deterministic:
    iteration is over bar-index-sorted pivots and ties break on wider span then
    the later end bar. Returns the pair ordered by bar index, or ``None``."""

    pts = sorted(same_kind, key=lambda p: p.bar_index)
    n = len(pts)
    if n < 2:
        return None
    max_outliers = int(TRENDLINE_ENVELOPE_MAX_OUTLIER_FRAC * n)
    best_key: tuple[int, int, int] | None = None
    best_pair: tuple[Pivot, Pivot] | None = None
    for i in range(n):
        for j in range(i + 1, n):
            a, b = pts[i], pts[j]
            band = TRENDLINE_ENVELOPE_TOUCH_BAND * ((a.price + b.price) / 2.0)
            touches = 0
            outliers = 0
            for p in pts:
                line = _line_value(a.bar_index, a.price, b.bar_index, b.price, p.bar_index)
                # Signed residual > 0 means p is on the WRONG side of the line.
                residual = (p.price - line) if side == "upper" else (line - p.price)
                if residual > band:
                    outliers += 1
                elif residual >= -band:
                    touches += 1  # within the band (incl. the two anchors)
                # else: comfortably inside the envelope — neither touch nor outlier
            if outliers > max_outliers:
                continue
            key = (touches, b.bar_index - a.bar_index, b.bar_index)
            if best_key is None or key > best_key:
                best_key = key
                best_pair = (a, b)
    return best_pair


def _touch_count(same_kind: Sequence[Pivot], a: Pivot, b: Pivot) -> int:
    """Pivots within the touch band of the line through `a` and `b`."""

    band = TRENDLINE_ENVELOPE_TOUCH_BAND * ((a.price + b.price) / 2.0)
    return sum(
        1
        for p in same_kind
        if abs(p.price - _line_value(a.bar_index, a.price, b.bar_index, b.price, p.bar_index))
        <= band
    )


def _prior_trend(closes: Sequence[float], bar: int) -> Direction:
    """Direction of the close over the `PRIOR_TREND_BARS` before `bar`."""

    start = bar - PRIOR_TREND_BARS
    if start < 0:
        return "neutral"
    if closes[bar] > closes[start]:
        return "bullish"
    if closes[bar] < closes[start]:
        return "bearish"
    return "neutral"


def _trendline_triggers(
    pattern: str,
    highs: Sequence[Pivot],
    lows: Sequence[Pivot],
    upper: tuple[Pivot, Pivot],
    lower: tuple[Pivot, Pivot],
) -> tuple[float | None, float | None, float | None, float | None]:
    """(trigger_up, trigger_down, invalidation_up, invalidation_down) on
    horizontals: the flat side of a triangle or rectangle, otherwise the latest
    swing high (an upside break) or swing low (a downside break)."""

    last_high = max(highs, key=lambda p: p.bar_index).price
    last_low = max(lows, key=lambda p: p.bar_index).price
    if pattern == "ascending_triangle":
        return max(upper[0].price, upper[1].price), None, last_low, None
    if pattern == "descending_triangle":
        return None, min(lower[0].price, lower[1].price), None, last_high
    if pattern == "rising_wedge":
        return None, last_low, None, max(upper[0].price, upper[1].price)
    if pattern == "falling_wedge":
        return last_high, None, min(lower[0].price, lower[1].price), None
    if pattern == "rectangle":
        top = max(upper[0].price, upper[1].price)
        bottom = min(lower[0].price, lower[1].price)
        return top, bottom, bottom, top
    return last_high, last_low, last_low, last_high


def _trendline_formation_at(
    pivots: Sequence[Pivot], eval_bar: int, closes: Sequence[float]
) -> _Formation | None:
    """Connect-the-extremes at one evaluation bar: take the pivots confirmed by
    `eval_bar` inside the trailing window, anchor each bounding line on the pivot
    pair forming the converging envelope for its side (ADR-0078), classify."""

    window = [
        p
        for p in pivots
        if p.bar_index + PIVOT_RIGHT <= eval_bar and p.bar_index >= eval_bar - TRENDLINE_WINDOW_BARS
    ]
    highs = [p for p in window if p.kind == "high"]
    lows = [p for p in window if p.kind == "low"]
    if len(highs) < 2 or len(lows) < 2:
        return None
    # Converging-envelope anchors (ADR-0078): the upper line rides the highs it
    # keeps at/below it, the lower line the lows it keeps at/above it, tolerating
    # a bounded number of outliers — so a lone spike pivot no longer drags the
    # boundary into a "V". Deterministic; real pivots, no regression (ADR-0048).
    upper = _envelope_pair(highs, "upper")
    lower = _envelope_pair(lows, "lower")
    if upper is None or lower is None:
        return None
    anchors = sorted([*upper, *lower], key=lambda p: (p.bar_index, p.kind))
    if not _width_ok(anchors[0], anchors[-1]):
        return None

    upper_rel = _rel_slope(upper[0].bar_index, upper[0].price, upper[1].bar_index, upper[1].price)
    lower_rel = _rel_slope(lower[0].bar_index, lower[0].price, lower[1].bar_index, lower[1].price)
    classified = _classify_trendlines(upper_rel, lower_rel)
    if classified is None:
        return None
    pattern, direction, break_direction = classified
    if pattern == "broadening" and (
        _touch_count(highs, *upper) + _touch_count(lows, *lower) < BROADENING_MIN_TOUCHES
    ):
        return None
    if pattern == "right_angled_broadening_ascending" and (
        _touch_count(lows, *lower) < RIGHT_ANGLED_FLAT_TOUCHES
    ):
        return None
    if pattern == "right_angled_broadening_descending" and (
        _touch_count(highs, *upper) < RIGHT_ANGLED_FLAT_TOUCHES
    ):
        return None
    if pattern == "rectangle":
        # A box continues the trend it interrupts until a side breaks.
        direction = _prior_trend(closes, anchors[0].bar_index)
    trigger_up, trigger_down, invalidation_up, invalidation_down = _trendline_triggers(
        pattern, highs, lows, upper, lower
    )

    x0 = anchors[0].bar_index
    height = _line_value(
        upper[0].bar_index, upper[0].price, upper[1].bar_index, upper[1].price, x0
    ) - _line_value(lower[0].bar_index, lower[0].price, lower[1].bar_index, lower[1].price, x0)
    lines = (
        LineSeg(start=_point(upper[0]), end=_point(upper[1]), role="upper_trendline"),
        LineSeg(start=_point(lower[0]), end=_point(lower[1]), role="lower_trendline"),
    )
    # The breakout line is the one a confirming close must clear: the upper for
    # bullish shapes, the lower for bearish; symmetrical watches both.
    if break_direction >= 0:
        bx1, bp1, bx2, bp2 = upper[0].bar_index, upper[0].price, upper[1].bar_index, upper[1].price
        ax1, ap1, ax2, ap2 = lower[0].bar_index, lower[0].price, lower[1].bar_index, lower[1].price
    else:
        bx1, bp1, bx2, bp2 = lower[0].bar_index, lower[0].price, lower[1].bar_index, lower[1].price
        ax1, ap1, ax2, ap2 = upper[0].bar_index, upper[0].price, upper[1].bar_index, upper[1].price
    return _Formation(
        pattern=pattern,
        direction=direction,
        completion_bar=eval_bar,
        pivots=tuple(anchors),
        lines=lines,
        strength=_trendline_strength(pattern, upper_rel, lower_rel),
        break_x1=bx1,
        break_p1=bp1,
        break_x2=bx2,
        break_p2=bp2,
        break_direction=break_direction,
        measured_height=abs(height),
        # The opposite bounding line: a close through it by the same margin
        # invalidates a directional shape (and confirms a symmetrical one).
        alt_x1=ax1,
        alt_p1=ap1,
        alt_x2=ax2,
        alt_p2=ap2,
        trigger_up=trigger_up,
        trigger_down=trigger_down,
        invalidation_up=invalidation_up,
        invalidation_down=invalidation_down,
    )


def _trendline_formations(pivots: Sequence[Pivot], closes: Sequence[float]) -> list[_Formation]:
    """Evaluate connect-the-extremes at every pivot-confirmation bar; emit each
    distinct anchor set (the formation identity) once, at the first bar where
    it classifies."""

    formations: list[_Formation] = []
    seen: set[tuple[str, tuple[tuple[int, str], ...]]] = set()
    eval_bars = sorted({p.bar_index + PIVOT_RIGHT for p in pivots})
    for eval_bar in eval_bars:
        formation = _trendline_formation_at(pivots, eval_bar, closes)
        if formation is None:
            continue
        identity = (
            formation.pattern,
            tuple((p.bar_index, p.kind) for p in formation.pivots),
        )
        if identity in seen:
            continue
        seen.add(identity)
        formations.append(formation)
    return formations


# --------------------------------------------------------------------------- #
# Basin family: rounding bottom / top, cup and handle (Plan 0119)                #
# --------------------------------------------------------------------------- #


def _horizontal(price: float, a: Pivot, b: Pivot) -> LineSeg:
    """A horizontal neckline at `price` spanning `a` to `b`."""

    return LineSeg(
        start=PivotPoint(ts=a.ts, price=price),
        end=PivotPoint(ts=b.ts, price=price),
        role="neckline",
    )


def _basin(
    bars: Sequence[Bar], atr_series: Sequence[float | None], a: Pivot, b: Pivot, top: bool
) -> tuple[Pivot, float] | None:
    """The basin between rims `a` and `b`: its extreme pivot and depth, or
    ``None`` unless it is deep enough, centred and rounded (a U, not a V)."""

    if not _width_ok(a, b):
        return None
    if abs(a.price - b.price) / max(a.price, b.price) > ROUNDING_RIM_TOL:
        return None
    inner = bars[a.bar_index + 1 : b.bar_index]
    if not inner:
        return None
    if top:
        offset, extreme = max(enumerate(inner), key=lambda t: (t[1].high, -t[0]))
        rim = max(a.price, b.price)
        depth = extreme.high - rim
        price = extreme.high
    else:
        offset, extreme = min(enumerate(inner), key=lambda t: (t[1].low, t[0]))
        rim = min(a.price, b.price)
        depth = rim - extreme.low
        price = extreme.low
    atr_b = atr_series[b.bar_index]
    if atr_b is None or depth < ROUNDING_MIN_DEPTH_ATR * atr_b:
        return None
    pos = (offset + 1) / (b.bar_index - a.bar_index)
    if not 0.25 <= pos <= 0.75:
        return None
    floor = ROUNDING_FLOOR_BAND * depth
    on_floor = sum(
        1 for bar in inner if (price - bar.high <= floor if top else bar.low - price <= floor)
    )
    if on_floor / len(inner) < ROUNDING_FLOOR_FRACTION:
        return None
    bottom = Pivot(
        bar_index=a.bar_index + 1 + offset,
        ts=extreme.event_ts,
        price=price,
        kind="high" if top else "low",
    )
    return bottom, depth


def _basin_formations(
    pivots: Sequence[Pivot], bars: Sequence[Bar], atr_series: Sequence[float | None]
) -> list[_Formation]:
    """Rounding bottoms (rims are swing highs), rounding tops (rims are swing
    lows) and the cup and handle (a rounding bottom plus a shallow handle low).
    Each basin's left rim is the latest earlier rim with no rim pivot between
    them beyond the shallower rim."""

    formations: list[_Formation] = []
    for top in (False, True):
        rim_kind = "low" if top else "high"
        rims = [p for p in pivots if p.kind == rim_kind]
        for j, b in enumerate(rims):
            for a in reversed(rims[:j]):
                between = [p for p in rims if a.bar_index < p.bar_index < b.bar_index]
                shallow = max(a.price, b.price) if top else min(a.price, b.price)
                if any((p.price < shallow) if top else (p.price > shallow) for p in between):
                    break
                found = _basin(bars, atr_series, a, b, top)
                if found is None:
                    continue
                extreme, depth = found
                trigger = min(a.price, b.price) if top else max(a.price, b.price)
                height = abs(trigger - extreme.price)
                formations.append(
                    _Formation(
                        pattern="rounding_top" if top else "rounding_bottom",
                        direction="bearish" if top else "bullish",
                        completion_bar=b.bar_index + PIVOT_RIGHT,
                        pivots=(a, extreme, b),
                        lines=(_horizontal(trigger, a, b),),
                        strength=1.0
                        - abs(a.price - b.price) / max(a.price, b.price) / ROUNDING_RIM_TOL,
                        break_x1=a.bar_index,
                        break_p1=trigger,
                        break_x2=b.bar_index,
                        break_p2=trigger,
                        break_direction=-1 if top else 1,
                        measured_height=height,
                        invalidate_level=extreme.price,
                        invalidate_direction=1 if top else -1,
                        trigger_up=None if top else trigger,
                        trigger_down=trigger if top else None,
                        invalidation_up=None if top else extreme.price,
                        invalidation_down=extreme.price if top else None,
                    )
                )
                if not top:
                    handle = _handle(pivots, a, b, extreme, depth, trigger)
                    if handle is not None:
                        formations.append(handle)
                break
    return formations


def _handle(
    pivots: Sequence[Pivot], a: Pivot, b: Pivot, bottom: Pivot, depth: float, trigger: float
) -> _Formation | None:
    """The cup's handle: the first swing low after the right rim, in the cup's
    upper half, within half the cup's length, with no swing high above the rim
    before it."""

    after = [p for p in pivots if p.bar_index > b.bar_index]
    handle = next((p for p in after if p.kind == "low"), None)
    if handle is None:
        return None
    if any(
        p.kind == "high" and p.price > trigger and p.bar_index < handle.bar_index for p in after
    ):
        return None
    if trigger - handle.price > HANDLE_MAX_RETRACE * depth:
        return None
    if handle.bar_index - b.bar_index > HANDLE_MAX_CUP_FRACTION * (b.bar_index - a.bar_index):
        return None
    return _Formation(
        pattern="cup_and_handle",
        direction="bullish",
        completion_bar=handle.bar_index + PIVOT_RIGHT,
        pivots=(a, bottom, b, handle),
        lines=(_horizontal(trigger, a, handle),),
        strength=1.0 - (trigger - handle.price) / (HANDLE_MAX_RETRACE * depth),
        break_x1=a.bar_index,
        break_p1=trigger,
        break_x2=handle.bar_index,
        break_p2=trigger,
        break_direction=1,
        measured_height=trigger - bottom.price,
        invalidate_level=handle.price,
        invalidate_direction=-1,
        trigger_up=trigger,
        invalidation_up=handle.price,
    )


# --------------------------------------------------------------------------- #
# Pole family: flags, pennants, high and tight (Plan 0119)                       #
# --------------------------------------------------------------------------- #


def _pole_formations(
    pivots: Sequence[Pivot], bars: Sequence[Bar], atr_series: Sequence[float | None]
) -> list[_Formation]:
    """A pole (a steep leg into a swing extreme: at least `FLAG_POLE_MIN_ATR`
    ATR long and `FLAG_POLE_MIN_RATE_ATR` ATR a bar) followed by a
    consolidation that holds the pole's upper half (the lower half for a bear
    pole). Read at the bar confirming the pole's extreme:
    ``high_and_tight`` when the consolidation stays in the top third with no
    close under the EMA 8, a pennant when its highs and lows contract, a flag
    otherwise. The trigger is the pole's extreme, the measured move the pole,
    and the break must come within half the pole's length."""

    ema8 = ema([b.close for b in bars], HIGH_TIGHT_EMA)
    formations: list[_Formation] = []
    for top in pivots:
        bull = top.kind == "high"
        f = top.bar_index + PIVOT_RIGHT
        if f >= len(bars):
            continue
        start_i = max(0, top.bar_index - FLAG_POLE_LOOKBACK)
        leg = bars[start_i : top.bar_index]
        if not leg:
            continue
        if bull:
            offset, origin = min(enumerate(leg), key=lambda t: (t[1].low, -t[0]))
            origin_price = origin.low
        else:
            offset, origin = max(enumerate(leg), key=lambda t: (t[1].high, t[0]))
            origin_price = origin.high
        origin_i = start_i + offset
        pole_bars = top.bar_index - origin_i
        pole = abs(top.price - origin_price)
        atr_o = atr_series[origin_i]
        if atr_o is None or pole_bars * FLAG_MAX_POLE_FRACTION < PIVOT_RIGHT:
            continue
        if pole < FLAG_POLE_MIN_ATR * atr_o or pole / pole_bars < FLAG_POLE_MIN_RATE_ATR * atr_o:
            continue
        cons = bars[top.bar_index + 1 : f + 1]
        if bull:
            retrace = (top.price - min(b.low for b in cons)) / pole
        else:
            retrace = (max(b.high for b in cons) - top.price) / pole
        if retrace > FLAG_MAX_RETRACE:
            continue
        contracting = all(
            cur.high <= prev.high and cur.low >= prev.low for prev, cur in pairwise(cons)
        )
        above_ema = all(
            (e := ema8[k]) is not None and bars[k].close >= e
            for k in range(top.bar_index + 1, f + 1)
        )
        if bull and retrace <= HIGH_TIGHT_MAX_RETRACE and above_ema:
            pattern = "high_and_tight"
            invalidation = top.price - HIGH_TIGHT_MAX_RETRACE * pole
        else:
            kind = "pennant" if contracting else "flag"
            pattern = f"{'bull' if bull else 'bear'}_{kind}"
            invalidation = top.price - FLAG_MAX_RETRACE * pole * (1 if bull else -1)
        origin_pivot = Pivot(
            bar_index=origin_i,
            ts=origin.event_ts,
            price=origin_price,
            kind="low" if bull else "high",
        )
        end = bars[f]
        formations.append(
            _Formation(
                pattern=pattern,
                direction="bullish" if bull else "bearish",
                completion_bar=f,
                pivots=(origin_pivot, top),
                lines=(
                    LineSeg(start=_point(origin_pivot), end=_point(top), role="base"),
                    LineSeg(
                        start=_point(top),
                        end=PivotPoint(ts=end.event_ts, price=top.price),
                        role="upper_trendline" if bull else "lower_trendline",
                    ),
                ),
                strength=1.0 - retrace / FLAG_MAX_RETRACE,
                break_x1=top.bar_index,
                break_p1=top.price,
                break_x2=f,
                break_p2=top.price,
                break_direction=1 if bull else -1,
                measured_height=pole,
                invalidate_level=invalidation,
                invalidate_direction=-1 if bull else 1,
                trigger_up=top.price if bull else None,
                trigger_down=None if bull else top.price,
                invalidation_up=invalidation if bull else None,
                invalidation_down=None if bull else invalidation,
                measure_basis="pole",
                scan_max_bars=max(0, int(pole_bars * FLAG_MAX_POLE_FRACTION) - PIVOT_RIGHT),
            )
        )
    return formations


# --------------------------------------------------------------------------- #
# Lifecycle: forming -> confirmed (trailing, never reading a future bar)        #
# --------------------------------------------------------------------------- #


def _hit(
    formation: _Formation,
    state: PatternState,
    bar_index: int,
    direction: Direction,
    target: float | None,
    extra_lines: tuple[LineSeg, ...] = (),
) -> ChartPatternHit:
    if direction == "bullish":
        trigger, invalidation = formation.trigger_up, formation.invalidation_up
    elif direction == "bearish":
        trigger, invalidation = formation.trigger_down, formation.invalidation_down
    else:
        trigger, invalidation = None, None
    move = (
        measured_move(trigger, formation.measured_height, direction, formation.measure_basis)
        if trigger is not None and direction != "neutral"
        else None
    )
    return ChartPatternHit(
        pattern=formation.pattern,
        state=state,
        direction=direction,
        bar_index=bar_index,
        pivots=[_point(p) for p in formation.pivots],
        lines=list(formation.lines) + list(extra_lines),
        target=target,
        strength=max(0.0, min(1.0, formation.strength)),
        trigger_level=trigger,
        invalidation=invalidation,
        height=formation.measured_height,
        measured_move=move,
    )


def _projection_line(
    formation: _Formation,
    bars: Sequence[Bar],
    bar: int,
    direction: Direction,
    target: float | None,
) -> LineSeg | None:
    """The measured-move projection as a **vertical** segment at the breakout bar
    (ADR-0078): from the broken line's price straight to the `target`. Confirmed
    hits only; ``None`` when there is no directional target. The endpoints share
    the breakout bar's timestamp, so no future timestamp is synthesised and the
    segment honestly shows magnitude + direction, not a time-to-target. The line
    picked matches `_target_at` exactly so `start` sits on the broken boundary
    and `end` on the target."""

    if target is None:
        return None
    if formation.break_direction == 0 and direction == "bearish":
        line = _line_value(
            formation.alt_x1, formation.alt_p1, formation.alt_x2, formation.alt_p2, bar
        )
    else:
        line = _line_value(
            formation.break_x1, formation.break_p1, formation.break_x2, formation.break_p2, bar
        )
    ts = bars[bar].event_ts
    return LineSeg(
        start=PivotPoint(ts=ts, price=line),
        end=PivotPoint(ts=ts, price=target),
        role="projection",
    )


def _target_at(formation: _Formation, bar: int, direction: Direction) -> float | None:
    """Measured-move projection from the breakout line at `bar` (geometry fact,
    never advice). A direction-less forming symmetrical triangle has none."""

    if direction == "neutral":
        return None
    if formation.break_direction == 0 and direction == "bearish":
        # Symmetrical triangle broken downward: project from the lower line.
        line = _line_value(
            formation.alt_x1, formation.alt_p1, formation.alt_x2, formation.alt_p2, bar
        )
    else:
        line = _line_value(
            formation.break_x1, formation.break_p1, formation.break_x2, formation.break_p2, bar
        )
    if direction == "bullish":
        return line + formation.measured_height
    return line - formation.measured_height


def _confirm_or_invalidate(
    formation: _Formation, bars: Sequence[Bar], atr_series: Sequence[float | None]
) -> tuple[int, Direction] | None:
    """Scan forward from the completion bar for the first close that breaks the
    breakout line by `BREAKOUT_ATR_MULT * ATR`, or stop on invalidation / scan
    horizon. Every comparison at bar `b` reads only `bars[0..=b]`."""

    n = len(bars)
    last = min(n - 1, formation.completion_bar + formation.scan_max_bars)
    for b in range(formation.completion_bar, last + 1):
        close = bars[b].close
        # Hard invalidation first: the formation is dead the bar this prints.
        if formation.invalidate_level is not None:
            if formation.invalidate_direction > 0 and close > formation.invalidate_level:
                return None
            if formation.invalidate_direction < 0 and close < formation.invalidate_level:
                return None
        atr_b = atr_series[b]
        if atr_b is None:
            continue  # margin undefined this early — cannot confirm yet
        margin = BREAKOUT_ATR_MULT * atr_b
        line = _line_value(
            formation.break_x1, formation.break_p1, formation.break_x2, formation.break_p2, b
        )
        if formation.break_direction > 0 and close > line + margin:
            return (b, "bullish")
        if formation.break_direction < 0 and close < line - margin:
            return (b, "bearish")
        if formation.break_direction == 0:
            # Symmetrical triangle: either bounding line confirms; check the
            # upper (bullish) side first, deterministically.
            if close > line + margin:
                return (b, "bullish")
            alt = _line_value(
                formation.alt_x1, formation.alt_p1, formation.alt_x2, formation.alt_p2, b
            )
            if close < alt - margin:
                return (b, "bearish")
        elif formation.pattern in _TRENDLINE_PATTERNS:
            # Directional trendline shape: a close through the opposite
            # bounding line by the same margin invalidates it.
            alt = _line_value(
                formation.alt_x1, formation.alt_p1, formation.alt_x2, formation.alt_p2, b
            )
            if formation.break_direction > 0 and close < alt - margin:
                return None
            if formation.break_direction < 0 and close > alt + margin:
                return None
    return None


def detect_chart_patterns(bars: Sequence[Bar]) -> list[ChartPatternHit]:
    """Detect classical chart patterns over `bars`, ordered by
    `(bar_index, pattern, state)`.

    Emits one `forming` hit per formation at its completion bar and one
    `confirmed` hit at its `k * ATR` breakout bar (when that break happens
    before invalidation / the scan horizon). Strictly trailing: a hit at bar
    `i` depends only on `bars[0..=i]`, so `detect_chart_patterns(bars[: i+1])`
    reproduces it byte-identically (the ADR-0048 anti-lookahead corollary).
    """

    if len(bars) <= PIVOT_LEFT + PIVOT_RIGHT:
        return []
    pivots = swing_pivots(bars, left=PIVOT_LEFT, right=PIVOT_RIGHT)
    if not pivots:
        return []
    atr_series = atr(bars, ATR_PERIOD)

    closes = [b.close for b in bars]
    formations = (
        _pivot_matched_formations(pivots)
        + _trendline_formations(pivots, closes)
        + _basin_formations(pivots, bars, atr_series)
        + _pole_formations(pivots, bars, atr_series)
    )
    hits: list[ChartPatternHit] = []
    for formation in formations:
        forming_target = _target_at(formation, formation.completion_bar, formation.direction)
        hits.append(
            _hit(
                formation, "forming", formation.completion_bar, formation.direction, forming_target
            )
        )
        confirmed = _confirm_or_invalidate(formation, bars, atr_series)
        if confirmed is not None:
            confirm_bar, confirm_direction = confirmed
            confirm_target = _target_at(formation, confirm_bar, confirm_direction)
            # The measured-move projection is drawn on confirmed hits only
            # (ADR-0078). Trendline family + H&S/inverse here (ph2 + ph5); the
            # doubles join in Plan 0083 ph8.
            projection = (
                _projection_line(formation, bars, confirm_bar, confirm_direction, confirm_target)
                if formation.pattern in _PROJECTION_PATTERNS
                else None
            )
            extra = (projection,) if projection is not None else ()
            hits.append(
                _hit(
                    formation,
                    "confirmed",
                    confirm_bar,
                    confirm_direction,
                    confirm_target,
                    extra,
                )
            )
    hits.sort(key=lambda h: (h.bar_index, h.pattern, _STATE_ORDER[h.state]))
    return hits


__all__ = [
    "ATR_PERIOD",
    "BREAKOUT_ATR_MULT",
    "BREAKOUT_SCAN_MAX_BARS",
    "CHART_PATTERNS",
    "DOUBLE_MATCH_TOL",
    "DOUBLE_PULLBACK_MIN_PCT",
    "FLAT_SLOPE_TOL_PER_BAR",
    "HS_SHOULDER_SYMMETRY_TOL",
    "MIN_TREND_SLOPE_PER_BAR",
    "NECKLINE_FLATNESS_TOL",
    "PATTERN_MAX_WIDTH_BARS",
    "PATTERN_MIN_WIDTH_BARS",
    "PIVOT_LEFT",
    "PIVOT_RIGHT",
    "TRENDLINE_CONVERGENCE_MIN",
    "TRENDLINE_STRENGTH_CONVERGENCE_REF",
    "TRENDLINE_WINDOW_BARS",
    "detect_chart_patterns",
]
