"""Plan 0119 phase 6: `divergence.graded_divergences` golden tests.

Geometry (the digest's double-positive example: two further lower lows while
OBV makes two higher lows): closing lows 90 @5, 85 @15, 80 @25 with rallies
between. Down bars trade 100, up bars 300, so OBV bottoms at -500, 500 and
1,500: two successive divergent swings, a strong double bullish divergence.
"""

from __future__ import annotations

from market_analyser.analysis.divergence import graded_divergences
from tests.analysis.synthetic import bars_from_closes, path, ts

_CLOSES = path([(0, 100.0), (5, 90.0), (10, 96.0), (15, 85.0), (20, 92.0), (25, 80.0), (30, 88.0)])
_VOLUMES = [1000.0] + [
    300.0 if _CLOSES[i] > _CLOSES[i - 1] else 100.0 for i in range(1, len(_CLOSES))
]
_BARS = bars_from_closes(_CLOSES, volumes=_VOLUMES)


def test_double_bullish_divergence_strong_on_obv() -> None:
    hits = graded_divergences(_BARS, "obv")

    assert len(hits) == 1
    hit = hits[0]
    assert (hit.oscillator, hit.kind, hit.swings, hit.grade) == (
        "obv",
        "regular_bullish",
        2,
        "strong",
    )
    assert [(p.ts, p.price) for p in hit.price_pivots] == [
        (ts(5), 90.0),
        (ts(15), 85.0),
        (ts(25), 80.0),
    ]
    assert [p.price for p in hit.oscillator_pivots] == [-500.0, 500.0, 1500.0]
    assert hit.bar_index == 28  # the 80 low is confirmed three bars later


def test_hidden_divergence_is_not_read_on_obv() -> None:
    # The lower closing highs (96, 92) meet higher OBV highs: hidden bearish on
    # OBV, which the owner's rule reads on RSI only.
    assert all(not h.kind.startswith("hidden") for h in graded_divergences(_BARS, "obv"))


def test_equal_low_grades_medium() -> None:
    closes = path([(0, 100.0), (5, 90.0), (10, 96.0), (15, 90.2), (20, 95.0)])
    volumes = [1000.0] + [
        300.0 if closes[i] > closes[i - 1] else 100.0 for i in range(1, len(closes))
    ]
    hits = graded_divergences(bars_from_closes(closes, volumes=volumes), "obv")

    # 90.2 is within 0.5% of 90: an equal low against a higher OBV low.
    assert [(h.kind, h.swings, h.grade) for h in hits] == [("regular_bullish", 1, "medium")]
