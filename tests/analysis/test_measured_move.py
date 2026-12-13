"""Plan 0119 phase 6: `analysis/measured_move.py` golden tests.

Geometry (the digest's triple-bottom example): lows at 100, peaks at 120; a
close through 120 projects the 20-point height to 140 linear (144 on log, the
same 1.2x ratio), and a level at 130 inside the projection is the real first
target.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.confirmation import zone_around
from market_analyser.analysis.measured_move import (
    extension_target,
    measured_move,
    obstacle,
    targets,
)
from market_analyser.analysis.types import KeyLevel
from tests.analysis.synthetic import ts


def _level(price: float) -> KeyLevel:
    return KeyLevel(
        zone=zone_around(price),
        tests=2,
        test_ts=[ts(0), ts(20)],
        polarity_flips=0,
        role="resistance",
        last_test_ts=ts(20),
        last_test_outcome="held",
        failed_breaks=0,
        chopped=False,
    )


def test_rectangle_breakout_measured_move_log_and_linear() -> None:
    move = measured_move(120.0, 20.0, "bullish")

    assert move is not None
    assert move.target_linear == 140.0
    assert move.target_log == pytest.approx(144.0)  # 120 * 120 / 100

    down = measured_move(100.0, 20.0, "bearish")
    assert down is not None
    assert down.target_linear == 80.0
    assert down.target_log == pytest.approx(100.0 * 100.0 / 120.0)


def test_obstacle_caps_the_first_target() -> None:
    move = measured_move(120.0, 20.0, "bullish")
    read = targets(121.0, "bullish", move, [_level(130.0)])

    assert read is not None
    assert read.basis == "measured_move"
    assert read.obstacle == pytest.approx(128.7)  # the 130 zone's near edge
    assert read.first_target == pytest.approx(128.7)
    assert read.second_target == pytest.approx(144.0)


def test_uncapped_move_is_the_first_target() -> None:
    read = targets(121.0, "bullish", measured_move(120.0, 20.0, "bullish"), [_level(150.0)])

    assert read is not None
    assert read.first_target == pytest.approx(144.0)
    assert (read.second_target, read.obstacle) == (None, None)


def test_structure_then_blue_sky_extension() -> None:
    structure = targets(121.0, "bullish", None, [_level(130.0)])
    assert structure is not None
    assert structure.basis == "structure"
    assert structure.first_target == pytest.approx(128.7)

    blue_sky = targets(121.0, "bullish", None, [], swing=(100.0, 120.0))
    assert blue_sky is not None
    assert blue_sky.basis == "extension"
    assert blue_sky.first_target == pytest.approx(132.36)  # 100 + 1.618 * 20

    assert targets(121.0, "bullish", None, []) is None


def test_extension_and_obstacle_mirror_for_shorts() -> None:
    assert extension_target(120.0, 100.0) == pytest.approx(87.64)
    assert obstacle([_level(90.0)], 100.0, 80.0, "bearish") == pytest.approx(90.9)
    assert obstacle([_level(110.0)], 100.0, 80.0, "bearish") is None


def test_degenerate_height_has_no_move() -> None:
    assert measured_move(100.0, 0.0, "bullish") is None
    assert measured_move(100.0, 100.0, "bullish") is None
