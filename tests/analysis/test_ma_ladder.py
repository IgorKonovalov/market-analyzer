"""Plan 0119 phase 6: `analysis/ma_ladder.py` golden tests.

Geometry (the digest's MA-ladder example: a run hugging the EMA 8 with the
EMA 34 / SMA 20 well below): closes compounding 1% a bar for 260 bars, so the
averages stack in order and their gaps widen (fanned). A flat stretch after
the run flattens the EMA 8 (the fan rolling over).
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.ma_ladder import ma_ladder, ma_slope
from tests.analysis.synthetic import bars_from_closes

_N = 260
_CLOSES = [100.0 * 1.01**k for k in range(_N)]


def test_ma_ladder_fanned_uptrend() -> None:
    read = ma_ladder(bars_from_closes(_CLOSES))

    assert [line.name for line in read.lines] == ["ema8", "sma20", "ema34", "sma50", "sma200"]
    assert all(line.slope == "rising" and line.price_above for line in read.lines)
    assert read.stack == "bullish"
    assert read.fanned is True
    assert read.flattening is False
    assert read.trend_state == "uptrend"
    assert read.trend_tier == "bullish"
    assert read.short_cross == "bullish"
    assert read.nearest_support is not None and read.nearest_support.name == "ema8"
    assert read.nearest_resistance is None

    # SMA 20 of a 1%-compounding series: the mean of the last 20 closes.
    sma20 = 100.0 * 1.01 ** (_N - 20) * (1.01**20 - 1) / 0.01 / 20
    line = next(line for line in read.lines if line.name == "sma20")
    assert line.value == pytest.approx(sma20)
    assert line.distance_pct == pytest.approx((_CLOSES[-1] - sma20) / sma20)


def test_flat_after_the_run_flattens_the_fan() -> None:
    closes = _CLOSES + [_CLOSES[-1]] * 40
    read = ma_ladder(bars_from_closes(closes))

    ema8 = next(line for line in read.lines if line.name == "ema8")
    assert ema8.slope == "flat"
    assert read.flattening is True
    assert read.fanned is False


def test_slope_rule_threshold() -> None:
    # 1.9% over 20 bars is 0.95% per 10 bars: flat. 2.1% is rising.
    assert ma_slope([100.0] + [None] * 19 + [101.9]) == "flat"
    assert ma_slope([100.0] + [None] * 19 + [102.1]) == "rising"
    assert ma_slope([100.0] + [None] * 19 + [97.9]) == "falling"
    assert ma_slope([None] * 21) is None
