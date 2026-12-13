"""Plan 0119 phase 6: `analysis/relative_strength.py` golden tests.

Geometry (the digest's relative-strength example: a coin up strongly while
the market is flat): the benchmark flat at 100 for 80 bars, the symbol rising
from 10 by 0.1 a bar. The ratio is close / 100; its SMA 50 is the mean of the
last 50 ratios, (10 + 0.1 * 54.5) / 100 = 0.1545.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.relative_strength import ratio_series, relative_strength
from tests.analysis.synthetic import bars_from_closes

_SYMBOL = bars_from_closes([10.0 + 0.1 * k for k in range(80)])
_BENCH = bars_from_closes([100.0] * 80, symbol="BTC-USD")


def test_outperformer_makes_new_ratio_highs_above_its_ma() -> None:
    read = relative_strength(_SYMBOL, _BENCH, "BTC-USD")

    assert read is not None
    assert read.benchmark == "BTC-USD"
    assert read.ratio == pytest.approx(0.179)
    assert read.ratio_ma == pytest.approx(0.1545)
    assert read.above_ma is True
    assert read.slope == "rising"
    assert (read.new_high, read.new_low) == (True, False)


def test_ratio_joins_on_shared_timestamps_only() -> None:
    assert len(ratio_series(_SYMBOL, _BENCH[10:])) == 70
    assert relative_strength(_SYMBOL[:5], _BENCH[10:], "BTC-USD") is None


def test_short_history_has_no_ma() -> None:
    read = relative_strength(_SYMBOL[:20], _BENCH, "BTC-USD")
    assert read is not None
    assert (read.ratio_ma, read.above_ma, read.slope) == (None, None, None)
