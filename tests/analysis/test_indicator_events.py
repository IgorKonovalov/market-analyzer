"""Plan 0119 phase 6: `indicators` failure swings, crosses and first MA tests.

- Failure swing (the digest's top example: RSI in overbought, a second push
  that fails to re-enter it, then a break of the swing low between).
- Golden cross baked in (the digest's cross-quality example: the 50 crosses
  the 200 with price already far above the cross level).
- First test of a moving average after price reclaims it.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.indicators import (
    first_ma_test,
    ma_crosses,
    rsi,
    rsi_failure_swings,
    sma,
)
from tests.analysis.synthetic import bars_from_closes, ts


def _walk(steps: list[float]) -> list[float]:
    closes = [100.0]
    for step in steps:
        closes.append(closes[-1] + step)
    return closes


def test_bearish_failure_swing_breaks_the_fail_point() -> None:
    # Chop, a rally into overbought (RSI peak @38), a pullback (RSI low @44), a
    # weaker rally (RSI peak @49, under 70), then a slide.
    closes = _walk(
        [1, -1] * 15 + [2, 2, 2, -1, 2, 2, 2, 2] + [-1.5] * 6 + [1, 1, -0.5, 1, 1] + [-2] * 8
    )
    series = rsi(closes)
    hits = rsi_failure_swings(bars_from_closes(closes))

    assert len(hits) == 1
    hit = hits[0]
    assert hit.kind == "bearish"
    assert hit.first_extreme == series[38] and hit.first_extreme >= 70.0
    assert hit.fail_point == series[44]
    assert hit.second_extreme == series[49] and hit.second_extreme < 70.0
    # RSI is under the fail point from bar 51, but the second peak is only
    # confirmed three bars after it prints: bar 52.
    assert (hit.bar_index, hit.ts) == (52, ts(52))


def test_golden_cross_baked_in() -> None:
    # 200 bars falling 0.5 a bar from 200, then rising 2 a bar.
    closes = [200.0 - 0.5 * k for k in range(200)] + [
        100.5 + 2.0 * (k - 199) for k in range(200, 300)
    ]
    crosses = ma_crosses(bars_from_closes(closes))

    assert [(c.kind, c.bar_index) for c in crosses] == [("golden", 244)]
    cross = crosses[0]
    # SMA 200 at bar 244: closes 45..199 average 139, closes 200..244 average 146.5.
    assert cross.level == pytest.approx((155 * 139.0 + 45 * 146.5) / 200)
    assert cross.close_distance_pct == pytest.approx((closes[244] - cross.level) / cross.level)
    assert cross.baked_in is True
    fast, slow = sma(closes, 50), sma(closes, 200)
    assert fast[243] is not None and slow[243] is not None and fast[243] < slow[243]


def test_first_test_of_the_ma_after_a_reclaim_holds() -> None:
    closes = [100.0] * 40 + [90.0] * 30 + [100.0] * 10 + [96.0, 101.0, 102.0]
    read = first_ma_test(bars_from_closes(closes), 20)

    assert read is not None
    assert (read.side, read.cross_index, read.test_index, read.outcome) == ("above", 70, 80, "held")
    # SMA 20 at bar 80: nine closes of 90, ten of 100, one of 96 -> 95.3;
    # the bar's low (95) reaches it and its close (96) holds above.
    assert sma(closes, 20)[80] == pytest.approx(95.3)


def test_first_test_pending_and_failed() -> None:
    base = [100.0] * 40 + [90.0] * 30 + [100.0] * 5
    pending = first_ma_test(bars_from_closes(base), 20)
    assert pending is not None
    assert (pending.outcome, pending.test_index) == ("pending", None)

    failed = first_ma_test(bars_from_closes([*base, 92.0]), 20)
    assert failed is not None
    # The close under the SMA is itself the latest cross: a new cross below.
    assert (failed.side, failed.cross_index, failed.outcome) == ("below", 75, "pending")
