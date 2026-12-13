"""Plan 0119 phase 6: `analysis/retest.py` golden tests.

- Throwback: broken resistance at 100 (zone 99 .. 101) retested from above and
  held, after an advance under a rising SMA 200 (the digest's throwback example:
  break of the lower-high box, a drop back into it that holds, continuation).
- Spring: support at 100 swept to 90 on heavy volume and closed back inside on
  the same bar (the digest's spring example), and a slower spring recaptured on
  the third bar; a breakdown that never comes back is not a spring.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.confirmation import confirm_break, zone_around
from market_analyser.analysis.retest import false_breaks, retest
from market_analyser.data.types import Bar
from tests.analysis.synthetic import bar

_ZONE = zone_around(100.0)  # 99 .. 101


def _advance_then(tail: list[tuple[float, float, float, float]]) -> list[Bar]:
    """220 bars climbing from 60 to 95 (a rising SMA 200), then `tail`."""

    bars = []
    for i in range(220):
        c = 60.0 + 35.0 * i / 219
        bars.append(bar(i, c, c + 1.0, c - 1.0, c))
    bars += [bar(220 + k, *t) for k, t in enumerate(tail)]
    return bars


_THROWBACK = [
    (95.0, 104.5, 95.0, 104.0),  # 220: break above 101
    (104.0, 106.0, 103.0, 105.0),
    (105.0, 108.0, 104.0, 107.0),
    (107.0, 107.0, 100.0, 100.8),  # 223: back into the zone, close inside
    (100.8, 103.5, 100.5, 103.0),  # 224: close above 101 again: held
]


def test_throwback_held_with_the_trend() -> None:
    bars = _advance_then(_THROWBACK)
    read = retest(bars, _ZONE, "up")
    # Confirmation reads the latest break: 223 closed back inside, 224 broke again.
    brk = confirm_break(bars, _ZONE, "up")
    assert (brk.state, brk.break_index) == ("confirmed", 224)

    assert read is not None
    assert read.kind == "throwback"
    assert read.break_index == 220
    assert read.touch_index == 223
    assert read.outcome == "held"
    assert read.resolved_index == 224
    assert read.with_trend is True  # the SMA 200 is rising


def test_throwback_pending_then_failed() -> None:
    pending = retest(_advance_then(_THROWBACK[:4]), _ZONE, "up")
    assert pending is not None
    assert (pending.outcome, pending.touch_index, pending.resolved_index) == ("pending", 223, None)

    failed_tail = [*_THROWBACK[:4], (100.8, 101.0, 97.0, 97.5)]
    bars = _advance_then(failed_tail)
    failed = retest(bars, _ZONE, "up")
    assert failed is not None
    assert (failed.outcome, failed.resolved_index) == ("failed", 224)


def test_no_retest_before_price_returns() -> None:
    read = retest(_advance_then(_THROWBACK[:3]), _ZONE, "up")
    assert read is not None
    assert (read.outcome, read.touch_index) == ("none", None)


def _over_support(tail: list[tuple[float, float, float, float, float]]) -> list[Bar]:
    bars = [bar(i, 103.0, 104.0, 102.0, 103.0) for i in range(25)]
    bars += [bar(25 + k, *t[:4], volume=t[4]) for k, t in enumerate(tail)]
    return bars


def test_spring_recaptured_on_the_sweep_bar() -> None:
    hits = false_breaks(_over_support([(102.0, 102.5, 90.0, 99.5, 5000.0)]), _ZONE)

    assert len(hits) == 1
    spring = hits[0]
    assert (spring.kind, spring.direction) == ("spring", "bullish")
    assert (spring.poke_index, spring.recapture_index) == (25, 25)
    assert spring.sweep_extreme == 90.0
    assert spring.poke_volume_ratio == pytest.approx(5.0)
    assert spring.heavy_poke is True
    assert spring.stop == pytest.approx(99.0 * 0.99)  # zone low minus 1%
    assert spring.wide_stop == pytest.approx(90.0 * 0.99)


def test_spring_recaptured_within_n_bars() -> None:
    tail = [
        (102.0, 102.0, 95.0, 96.0, 1000.0),  # 25: close below the zone
        (96.0, 97.5, 94.0, 97.0, 1000.0),
        (97.0, 100.5, 96.5, 100.0, 1000.0),  # 27: close back inside, 2 bars later
    ]
    hits = false_breaks(_over_support(tail), _ZONE)

    assert [(h.kind, h.poke_index, h.recapture_index, h.sweep_extreme) for h in hits] == [
        ("spring", 25, 27, 94.0)
    ]
    assert hits[0].heavy_poke is False


def test_breakdown_without_recapture_is_not_a_spring() -> None:
    tail = [(102.0, 102.0, 95.0, 96.0, 1000.0)] + [(96.0, 97.0, 93.0, 95.0, 1000.0)] * 4
    assert false_breaks(_over_support(tail), _ZONE) == []


def test_upthrust_mirrors() -> None:
    bars = [bar(i, 97.0, 98.0, 96.0, 97.0) for i in range(25)]
    bars.append(bar(25, 98.0, 106.0, 97.5, 100.0))
    hits = false_breaks(bars, _ZONE)

    assert [(h.kind, h.direction, h.sweep_extreme) for h in hits] == [
        ("upthrust", "bearish", 106.0)
    ]
    assert hits[0].stop == pytest.approx(101.0 * 1.01)
    assert hits[0].wide_stop == pytest.approx(106.0 * 1.01)
