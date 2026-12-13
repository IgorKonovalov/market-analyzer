"""Relative strength against the market (Plan 0119).

Relative strength here is the symbol's close over the benchmark's (BTC) close
on the same timeframe, joined on bar timestamps; not RSI. The read is the
ratio against its 50-bar moving average, the average's slope, and whether the
latest ratio is a new high or low of the lookback. Reads cached benchmark bars
the caller passes in; no new source. Pure, trailing, deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.ma_ladder import ma_slope
from market_analyser.analysis.types import RelativeStrength
from market_analyser.data.types import Bar

RS_MA_PERIOD = 50
RS_LOOKBACK = 50  # new high / low of the ratio over this many joined bars


def ratio_series(bars: Sequence[Bar], benchmark: Sequence[Bar]) -> list[float]:
    """Symbol / benchmark closes on the timestamps both series have, in the
    symbol's order. Benchmark bars with a zero close are skipped."""

    bench = {b.event_ts: b.close for b in benchmark}
    out: list[float] = []
    for bar in bars:
        ref = bench.get(bar.event_ts)
        if ref is not None and ref > 0:
            out.append(bar.close / ref)
    return out


def relative_strength(
    bars: Sequence[Bar],
    benchmark: Sequence[Bar],
    benchmark_symbol: str,
    lookback: int = RS_LOOKBACK,
) -> RelativeStrength | None:
    """The relative-strength read at the last joined bar, ``None`` when the
    series share no timestamps."""

    ratios = ratio_series(bars, benchmark)
    if not ratios:
        return None
    latest = ratios[-1]
    ma = ind.sma(ratios, RS_MA_PERIOD) if len(ratios) >= RS_MA_PERIOD else []
    ma_value = ma[-1] if ma else None
    window = ratios[-lookback:]
    return RelativeStrength(
        benchmark=benchmark_symbol,
        ratio=latest,
        ratio_ma=ma_value,
        above_ma=None if ma_value is None else latest > ma_value,
        slope=ma_slope(ma) if ma else None,
        new_high=len(window) > 1 and latest >= max(window),
        new_low=len(window) > 1 and latest <= min(window),
        lookback=lookback,
    )


__all__ = ["RS_LOOKBACK", "RS_MA_PERIOD", "ratio_series", "relative_strength"]
