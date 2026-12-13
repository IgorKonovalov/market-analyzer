"""Plan 0119 phase 6: `levels.key_levels` golden tests.

- Range (the digest's well-formed-level example: a range high box touched three
  times, a range low box twice, full swings between): highs 121 @10/40/70,
  lows 99 @25/55, swings of 22 points against an ATR near 3.
- Polarity flip: resistance at 121 @10, a dip, a breakout to 141, a pullback
  that holds 119 @45: one level tested from both sides with a close through it
  between.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.levels import key_levels
from tests.analysis.synthetic import bars_from_path, ts


def test_range_boundaries_are_key_levels_with_separate_tests() -> None:
    bars = bars_from_path(
        [(0, 110.0), (10, 120.0), (25, 100.0), (40, 120.0), (55, 100.0), (70, 120.0), (80, 110.0)]
    )
    levels = key_levels(bars)

    assert [(lv.zone.level, lv.tests, lv.role) for lv in levels] == [
        (99.0, 2, "support"),
        (121.0, 3, "resistance"),
    ]
    top = levels[1]
    assert (top.zone.low, top.zone.high) == pytest.approx((119.79, 122.21))
    assert top.test_ts == [ts(10), ts(40), ts(70)]
    assert (top.polarity_flips, top.last_test_outcome) == (0, "held")
    assert (top.failed_breaks, top.chopped) == (0, False)


def test_polarity_flip_qualifies_and_is_counted() -> None:
    bars = bars_from_path(
        [(0, 100.0), (10, 120.0), (18, 110.0), (30, 140.0), (45, 120.0), (55, 135.0)]
    )
    flipped = [lv for lv in key_levels(bars) if lv.polarity_flips]

    assert len(flipped) == 1
    level = flipped[0]
    assert level.zone.level == pytest.approx(120.0)  # mean of 121 and 119
    assert (level.tests, level.polarity_flips, level.role) == (2, 1, "support")


def test_one_poke_is_not_a_key_level() -> None:
    bars = bars_from_path([(0, 100.0), (10, 120.0), (20, 100.0)])
    assert key_levels(bars) == []
