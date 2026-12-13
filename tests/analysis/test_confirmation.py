"""Plan 0119 phase 6: `analysis/confirmation.py` golden tests.

Geometry: a range topped at 77 for a few weeks, long on the break of 77 (the
digest's time-filter worked example). The zone is 77 ± 1% = 76.23 .. 77.77.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.confirmation import confirm_break, zone_around
from market_analyser.data.types import Bar
from tests.analysis.synthetic import bar

_ZONE = zone_around(77.0)


def _range_then(tail: list[tuple[float, float, float, float, float]]) -> list[Bar]:
    """25 bars ranging under 77 (close 75, high 76) then the `tail` bars
    (o, h, l, c, volume)."""

    bars = [bar(i, 75.0, 76.0, 74.0, 75.0) for i in range(25)]
    bars += [bar(25 + k, *t[:4], volume=t[4]) for k, t in enumerate(tail)]
    return bars


_BREAKOUT = [
    (75.0, 78.5, 75.0, 78.0, 2000.0),  # bar 25: first close beyond 77.77
    (78.0, 80.0, 77.5, 79.5, 1000.0),
    (79.5, 81.0, 79.0, 80.0, 1000.0),  # furthest close 80, furthest high 81
]


def test_zone_is_one_percent_or_the_touch_span() -> None:
    assert (_ZONE.level, _ZONE.low, _ZONE.high) == pytest.approx((77.0, 76.23, 77.77))
    wide = zone_around(100.0, touch_low=97.0, touch_high=100.5)
    assert (wide.low, wide.high) == pytest.approx((97.0, 101.0))


def test_rectangle_breakout_confirmed_with_every_filter() -> None:
    read = confirm_break(_range_then(_BREAKOUT), _ZONE, "up")

    assert read.state == "confirmed"
    assert read.break_index == 25
    assert read.closes_beyond == 3
    assert read.two_closes is True
    assert read.pct_beyond == pytest.approx((80.0 - 77.0) / 77.0)
    assert read.pct_filter is True  # 80 >= 77 * 1.03 = 79.31
    assert read.volume_ratio == pytest.approx(2.0)  # 2000 over the prior-20 mean of 1000
    assert read.volume_confirmed is True
    assert read.move_pct == pytest.approx((81.0 - 77.0) / 77.0)
    assert read.failed_move is False  # 5.19% >= 5%
    assert read.failed_index is None


def test_wick_through_without_a_close_stays_pending() -> None:
    read = confirm_break(_range_then([(75.0, 79.0, 75.0, 77.5, 3000.0)]), _ZONE, "up")

    assert read.state == "pending"
    assert read.break_index is None
    assert read.closes_beyond == 0


def test_close_back_inside_fails_the_break() -> None:
    tail = [*_BREAKOUT[:1], (78.0, 78.2, 76.5, 77.0, 1000.0)]
    read = confirm_break(_range_then(tail), _ZONE, "up")

    assert read.state == "failed"
    assert (read.break_index, read.failed_index) == (25, 26)
    assert read.closes_beyond == 1
    assert read.two_closes is False
    assert read.pct_filter is False  # 78 is 1.3% past 77


def test_downside_break_mirrors() -> None:
    bars = [bar(i, 79.0, 80.0, 78.0, 79.0) for i in range(25)]
    bars.append(bar(25, 79.0, 79.0, 74.0, 74.5))
    read = confirm_break(bars, _ZONE, "down")

    assert read.state == "confirmed"
    assert read.break_index == 25
    assert read.pct_beyond == pytest.approx((77.0 - 74.5) / 77.0)


def test_deterministic() -> None:
    bars = _range_then(_BREAKOUT)
    assert confirm_break(bars, _ZONE, "up") == confirm_break(list(bars), _ZONE, "up")
