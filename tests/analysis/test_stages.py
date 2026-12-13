"""Plan 0119 phase 6: `analysis/stages.py` golden tests.

Geometry (the digest's stage example, weekly): a flat base, an advance, a
flat top, a decline, around the 30-week SMA. Closes: 60 weeks at 100, 60
weeks climbing to 200, 60 weeks at 200, 60 weeks falling to 100.
"""

from __future__ import annotations

from market_analyser.analysis.stages import stage, stage_series
from market_analyser.data.types import Bar
from tests.analysis.synthetic import bars_from_path

_ANCHORS = [(0, 100.0), (59, 100.0), (119, 200.0), (179, 200.0), (239, 100.0)]


def _weekly() -> list[Bar]:
    return bars_from_path(_ANCHORS, timeframe="1w")


def test_full_stage_cycle_on_the_30_week_sma() -> None:
    bars = _weekly()
    # The SMA 30 slope needs 30 + 20 bars; before that there is no stage.
    assert stage(bars[:49], "1w") is None

    base = stage(bars[:60], "1w")
    assert base is not None
    assert (base.stage, base.ma_period, base.slope, base.since_index) == (1, 30, "flat", 49)

    advance = stage(bars[:120], "1w")
    assert advance is not None
    assert (advance.stage, advance.slope, advance.close_above) == (2, "rising", True)

    top = stage(bars[:180], "1w")
    assert top is not None
    assert (top.stage, top.slope) == (3, "flat")

    decline = stage(bars, "1w")
    assert decline is not None
    assert (decline.stage, decline.slope, decline.close_above) == (4, "falling", False)


def test_stage_runs_in_order_and_is_trailing() -> None:
    bars = _weekly()
    full = stage_series(bars, 30)
    runs = [s for i, s in enumerate(full) if s is not None and (i == 0 or full[i - 1] != s)]
    assert runs == [1, 2, 3, 4]
    assert stage_series(bars[:150], 30) == full[:150]


def test_no_stage_ma_for_intraday_timeframes() -> None:
    assert stage(_weekly(), "4h") is None
