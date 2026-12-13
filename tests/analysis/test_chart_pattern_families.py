"""Plan 0119 phase 6: the new `chart_patterns` families, golden tests.

Each fixture rebuilds one digest worked example on a piecewise-linear path
(high / low = base ± 1, so swing highs print at anchor + 1 and swing lows at
anchor - 1). Every hit carries its horizontal trigger, invalidation, height
and log measured move; the values below are computed from the anchors.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.chart_patterns import (
    ATR_PERIOD,
    BREAKOUT_ATR_MULT,
    detect_chart_patterns,
)
from market_analyser.analysis.indicators import atr
from market_analyser.analysis.types import ChartPatternHit
from market_analyser.data.types import Bar
from tests.analysis.synthetic import bar, bars_from_path


def _hits(bars: list[Bar], pattern: str) -> list[ChartPatternHit]:
    return [h for h in detect_chart_patterns(bars) if h.pattern == pattern]


def _first_close_above(bars: list[Bar], level: float, start: int) -> int:
    """The first bar from `start` whose close clears `level` by the module's
    k * ATR breakout margin."""

    series = atr(bars, ATR_PERIOD)
    return next(
        k
        for k in range(start, len(bars))
        if (a := series[k]) is not None and bars[k].close > level + BREAKOUT_ATR_MULT * a
    )


def _shape(hit: ChartPatternHit) -> tuple[object, ...]:
    move = hit.measured_move
    return (
        hit.bar_index,
        hit.state,
        hit.direction,
        hit.trigger_level,
        hit.invalidation,
        hit.height,
        move.target_log if move is not None else None,
    )


def test_rectangle_breakout_measured_move() -> None:
    # An advance into a 100-120 box (highs 121, lows 99), then a break up: the
    # box continues the prior trend, so it reads bullish while it forms.
    bars = bars_from_path(
        [
            (0, 70.0),
            (25, 120.0),
            (40, 100.0),
            (55, 120.0),
            (70, 100.0),
            (85, 120.0),
            (100, 100.0),
            (110, 135.0),
        ]
    )
    hits = _hits(bars, "rectangle")
    first = hits[0]
    assert _shape(first) == (
        73,
        "forming",
        "bullish",
        121.0,
        99.0,
        22.0,
        pytest.approx(121.0**2 / 99.0),
    )
    confirmed = [h for h in hits if h.state == "confirmed"]
    assert confirmed
    assert confirmed[0].bar_index == _first_close_above(bars, 121.0, 100)
    assert confirmed[0].trigger_level == 121.0


def test_triple_bottom_trigger_is_the_higher_peak() -> None:
    bars = bars_from_path(
        [(0, 130.0), (10, 100.0), (20, 120.0), (30, 100.0), (40, 120.0), (50, 100.0), (60, 135.0)]
    )
    hits = _hits(bars, "triple_bottom")
    assert [_shape(h) for h in hits] == [
        (53, "forming", "bullish", 121.0, 99.0, 22.0, pytest.approx(121.0**2 / 99.0)),
        (
            _first_close_above(bars, 121.0, 50),
            "confirmed",
            "bullish",
            121.0,
            99.0,
            22.0,
            pytest.approx(121.0**2 / 99.0),
        ),
    ]


# A flat base at 100, a 10-bar pole to 140 (low 99 -> high 141, 42 points).
_POLE = [(0, 100.0), (30, 100.0), (40, 140.0)]


def test_high_and_tight_holds_the_top_third_above_the_ema8() -> None:
    bars = bars_from_path([*_POLE, (43, 137.0), (44, 146.0), (48, 150.0)])
    hits = _hits(bars, "high_and_tight")
    # Invalidation: the top third's floor, 141 - 42 / 3 = 127.
    assert [_shape(h) for h in hits] == [
        (43, "forming", "bullish", 141.0, 127.0, 42.0, pytest.approx(141.0**2 / 99.0)),
        (44, "confirmed", "bullish", 141.0, 127.0, 42.0, pytest.approx(141.0**2 / 99.0)),
    ]
    assert hits[0].measured_move is not None
    assert hits[0].measured_move.basis == "pole"


def test_bull_flag_retraces_under_half_the_pole() -> None:
    # Flag to 125 (low 124): a 40% retrace, deeper than high and tight allows.
    bars = bars_from_path([*_POLE, (43, 125.0), (45, 145.0), (48, 150.0)])
    hits = _hits(bars, "bull_flag")
    assert [_shape(h) for h in hits] == [
        (43, "forming", "bullish", 141.0, 120.0, 42.0, pytest.approx(141.0**2 / 99.0)),
        (45, "confirmed", "bullish", 141.0, 120.0, 42.0, pytest.approx(141.0**2 / 99.0)),
    ]


def test_bear_flag_mirrors() -> None:
    bars = bars_from_path(
        [(0, 140.0), (30, 140.0), (40, 100.0), (43, 112.0), (45, 92.0), (48, 88.0)]
    )
    hits = _hits(bars, "bear_flag")
    assert [_shape(h) for h in hits] == [
        (43, "forming", "bearish", 99.0, 120.0, 42.0, pytest.approx(99.0**2 / 141.0)),
        (45, "confirmed", "bearish", 99.0, 120.0, 42.0, pytest.approx(99.0**2 / 141.0)),
    ]


def test_bear_pennant_contracts_after_the_pole() -> None:
    bars = bars_from_path([(0, 140.0), (30, 140.0), (40, 100.0)])
    bars += [
        bar(41, 103.0, 106.0, 100.0, 104.0),
        bar(42, 104.0, 105.0, 101.0, 103.0),
        bar(43, 103.0, 104.5, 101.5, 103.5),
        bar(44, 103.5, 103.5, 94.0, 95.0),
    ]
    hits = _hits(bars, "bear_pennant")
    assert [(h.bar_index, h.state, h.trigger_level) for h in hits] == [
        (43, "forming", 99.0),
        (44, "confirmed", 99.0),
    ]


def test_cup_and_handle_and_its_rounding_bottom() -> None:
    # Rims 121 @10 and @60 around a flat floor at 99; a handle low at 111 @66.
    bars = bars_from_path(
        [(0, 110.0), (10, 120.0), (25, 100.0), (45, 100.0), (60, 120.0), (66, 112.0), (72, 125.0)]
    )
    breakout = _first_close_above(bars, 121.0, 66)
    log_target = pytest.approx(121.0**2 / 99.0)
    assert [_shape(h) for h in _hits(bars, "rounding_bottom")] == [
        (63, "forming", "bullish", 121.0, 99.0, 22.0, log_target),
        (breakout, "confirmed", "bullish", 121.0, 99.0, 22.0, log_target),
    ]
    assert [_shape(h) for h in _hits(bars, "cup_and_handle")] == [
        (69, "forming", "bullish", 121.0, 111.0, 22.0, log_target),
        (breakout, "confirmed", "bullish", 121.0, 111.0, 22.0, log_target),
    ]


def test_v_shape_is_not_a_rounding_bottom() -> None:
    bars = bars_from_path([(0, 110.0), (10, 120.0), (30, 100.0), (50, 120.0), (60, 110.0)])
    assert _hits(bars, "rounding_bottom") == []


def test_rounding_top_mirrors() -> None:
    bars = bars_from_path(
        [(0, 90.0), (10, 80.0), (25, 100.0), (45, 100.0), (60, 80.0), (66, 88.0), (75, 70.0)]
    )
    hits = _hits(bars, "rounding_top")
    assert hits
    assert _shape(hits[0]) == (
        63,
        "forming",
        "bearish",
        79.0,
        101.0,
        22.0,
        pytest.approx(79.0**2 / 101.0),
    )


def test_rising_channel_breaks_down_through_the_last_higher_low() -> None:
    # Highs 111/121/131 and lows 104/114/124 on parallel lines, 0.5 a bar.
    bars = bars_from_path(
        [
            (0, 100.0),
            (10, 110.0),
            (20, 105.0),
            (30, 120.0),
            (40, 115.0),
            (50, 130.0),
            (60, 125.0),
            (66, 128.0),
            (75, 105.0),
        ]
    )
    hits = _hits(bars, "rising_channel")
    assert (hits[0].bar_index, hits[0].state, hits[0].direction, hits[0].trigger_level) == (
        43,
        "forming",
        "neutral",
        None,
    )
    assert hits[0].height == pytest.approx(12.0)  # 111 over the lower line's 99 at bar 10
    first_break = next(h for h in hits if h.state == "confirmed")
    assert (first_break.direction, first_break.trigger_level, first_break.invalidation) == (
        "bearish",
        114.0,
        121.0,
    )


def test_broadening_needs_five_touches() -> None:
    # Highs 111/116/121 rising, lows 94/89/84 falling: the fifth touch (121 @50)
    # confirms at bar 53.
    bars = bars_from_path(
        [
            (0, 100.0),
            (10, 110.0),
            (20, 95.0),
            (30, 115.0),
            (40, 90.0),
            (50, 120.0),
            (60, 85.0),
            (70, 100.0),
        ]
    )
    hits = _hits(bars, "broadening")
    assert (hits[0].bar_index, hits[0].direction) == (53, "neutral")
    assert hits[0].height == pytest.approx(14.5)


def test_right_angled_broadening_needs_four_flat_touches() -> None:
    # Lows flat at 89 @10/20/30/40, highs 111/114/117/120 rising.
    bars = bars_from_path(
        [
            (0, 100.0),
            (5, 110.0),
            (10, 90.0),
            (15, 113.0),
            (20, 90.0),
            (25, 116.0),
            (30, 90.0),
            (35, 119.0),
            (40, 90.0),
            (45, 105.0),
        ]
    )
    hits = _hits(bars, "right_angled_broadening_ascending")
    assert (hits[0].bar_index, hits[0].direction) == (43, "neutral")


def test_new_families_are_trailing() -> None:
    bars = bars_from_path([*_POLE, (43, 125.0), (45, 145.0), (48, 150.0)])
    full = detect_chart_patterns(bars)
    for k in range(len(bars)):
        assert detect_chart_patterns(bars[: k + 1]) == [h for h in full if h.bar_index <= k]
