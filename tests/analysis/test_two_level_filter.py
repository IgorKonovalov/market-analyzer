"""Plan 0119 phase 6: `analysis/two_level_filter.py` golden tests.

Geometry (the digest's two-level filter example): lower highs on one falling
line (closes 120 @5, 115 @15, 110 @25, slope -0.5 a bar), a decline to 90, a
lower high at 100 @40 under the line, a dip to 92 and a rally of 1.2 a bar.
The rally closes through the line (122.5 - 0.5k) at bar 50 (98 > 97.5) while
still under the 100 lower high: armed. It closes over 100 at bar 52 (100.4):
confirmed.
"""

from __future__ import annotations

from market_analyser.analysis.two_level_filter import close_pivots, two_level_filter
from tests.analysis.synthetic import bars_from_path, ts

_ANCHORS = [
    (0, 100.0),
    (5, 120.0),
    (10, 105.0),
    (15, 115.0),
    (20, 102.0),
    (25, 110.0),
    (35, 90.0),
    (40, 100.0),
    (45, 92.0),
    (55, 104.0),
]


def test_close_pivots_are_the_interior_anchors() -> None:
    pivots = close_pivots(bars_from_path(_ANCHORS))
    assert [(p.bar_index, p.kind, p.price) for p in pivots] == [
        (5, "high", 120.0),
        (10, "low", 105.0),
        (15, "high", 115.0),
        (20, "low", 102.0),
        (25, "high", 110.0),
        (35, "low", 90.0),
        (40, "high", 100.0),
        (45, "low", 92.0),
    ]


def test_trendline_break_then_lower_high_break_confirms() -> None:
    read = two_level_filter(bars_from_path(_ANCHORS), "bullish")

    assert read is not None
    assert read.state == "confirmed"
    assert read.touches == 3
    assert (read.trendline.start.price, read.trendline.end.price) == (120.0, 110.0)
    assert (read.trendline.start.ts, read.trendline.end.ts) == (ts(5), ts(25))
    assert read.horizontal_level == 100.0
    assert read.horizontal_ts == ts(42)  # the lower high is known 2 bars after it prints
    assert (read.armed_index, read.confirmed_index, read.failed_index) == (50, 52, None)


def test_diagonal_break_alone_only_arms() -> None:
    read = two_level_filter(bars_from_path(_ANCHORS)[:51], "bullish")

    assert read is not None
    assert (read.state, read.armed_index, read.confirmed_index) == ("armed", 50, None)


def test_before_the_diagonal_break_it_is_idle() -> None:
    read = two_level_filter(bars_from_path(_ANCHORS)[:50], "bullish")

    assert read is not None
    assert (read.state, read.horizontal_level) == ("idle", 100.0)


def test_close_back_under_the_line_fails() -> None:
    anchors = [*_ANCHORS[:-1], (50, 98.0), (53, 90.0)]
    read = two_level_filter(bars_from_path(anchors), "bullish")

    assert read is not None
    assert (read.state, read.armed_index, read.failed_index) == ("failed", 50, 51)


def test_no_line_without_three_successive_lower_highs() -> None:
    assert (
        two_level_filter(bars_from_path([(0, 100.0), (10, 120.0), (20, 100.0)]), "bullish") is None
    )
