"""Plan 0119 phase 6: `analysis/bars.py` golden tests.

Geometry (the digest's double-inside example): a wide mother bar, two inside
bars coiling inside it, a close above the mother's high, then an outside bar
and a narrow inside bar that is also the narrowest of the last 7.
"""

from __future__ import annotations

from market_analyser.analysis.bars import detect_bar_signals
from tests.analysis.synthetic import bar, bars_from_path

_BARS = [
    bar(0, 100.0, 110.0, 90.0, 100.0, 1000.0),  # mother
    bar(1, 100.0, 105.0, 95.0, 101.0, 1600.0),  # inside, 1.6x the mother's volume: a hook
    bar(2, 101.0, 103.0, 97.0, 99.0, 500.0),  # inside again: double inside
    bar(3, 101.0, 109.0, 100.0, 108.0),  # still under the mother's high
    bar(4, 108.0, 113.0, 107.0, 112.0),  # close 112 > 110: the double-inside break
    bar(5, 112.0, 115.0, 104.0, 106.0),  # outside bar, closing down
    bar(6, 106.0, 107.0, 105.0, 106.5),  # inside bar 5, range 2: NR7
]


def test_double_inside_break_bullish() -> None:
    signals = detect_bar_signals(_BARS)

    assert [
        (s.bar_index, s.kind, s.direction, s.mother_high, s.mother_low, s.volume_hook)
        for s in signals
    ] == [
        (1, "inside_bar", "neutral", 110.0, 90.0, True),
        (2, "double_inside", "neutral", 110.0, 90.0, False),
        (2, "inside_bar", "neutral", 105.0, 95.0, False),
        (4, "double_inside_break", "bullish", 110.0, 90.0, False),
        (5, "outside_bar", "bearish", 113.0, 107.0, False),
        (6, "inside_bar", "neutral", 115.0, 104.0, False),
        (6, "narrow_range", "neutral", 107.0, 105.0, False),
    ]


def test_equilibrium_lower_high_and_higher_low() -> None:
    # Swing highs 121 @5 and 116 @15, swing lows 89 @10 and 94 @20 (spread 1):
    # the narrowing is known when the 94 low confirms, two bars later.
    bars = bars_from_path(
        [(0, 100.0), (5, 120.0), (10, 90.0), (15, 115.0), (20, 95.0), (25, 105.0)]
    )
    eq = [s for s in detect_bar_signals(bars) if s.kind == "equilibrium"]

    assert [(s.bar_index, s.mother_high, s.mother_low) for s in eq] == [(22, 121.0, 89.0)]


def test_trailing() -> None:
    full = detect_bar_signals(_BARS)
    for k in range(len(_BARS)):
        assert detect_bar_signals(_BARS[: k + 1]) == [s for s in full if s.bar_index <= k]
