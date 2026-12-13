"""Bollinger band-width squeeze (Plan 0119).

The squeeze is a timing clue, not a direction: the band-width (Bollinger 20 / 2
on closes) at its lowest of the trailing window means a volatile move is more
likely. The window default is 150 bars, the "tightest in months" reading the
reference curriculum describes. Pure, trailing, deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.types import SqueezeRead
from market_analyser.data.types import Bar

BB_PERIOD = 20
BB_STD = 2.0
SQUEEZE_WINDOW = 150  # squeeze on = band-width at its lowest of the last 150 bars


def squeeze_flags(bbw: Sequence[float | None], window: int = SQUEEZE_WINDOW) -> list[bool]:
    """Per bar: is the band-width the lowest of its trailing `window` defined
    values (ties count as lowest)? Reads only `bbw[0..=i]`."""

    out: list[bool] = []
    for i, value in enumerate(bbw):
        if value is None:
            out.append(False)
            continue
        sample = [v for v in bbw[max(0, i - window + 1) : i + 1] if v is not None]
        out.append(value <= min(sample))
    return out


def squeeze(bars: Sequence[Bar], window: int = SQUEEZE_WINDOW) -> SqueezeRead | None:
    """The squeeze read at the last bar, ``None`` while the band is undefined."""

    if not bars:
        return None
    bbw = ind.bollinger_bandwidth([b.close for b in bars], BB_PERIOD, BB_STD)
    latest = bbw[-1]
    if latest is None:
        return None
    sample = [v for v in bbw[-window:] if v is not None]
    flags = squeeze_flags(bbw, window)
    last_on = next((i for i in range(len(flags) - 1, -1, -1) if flags[i]), None)
    return SqueezeRead(
        bbw=latest,
        window_low=min(sample),
        percentile=100.0 * sum(1 for v in sample if v <= latest) / len(sample),
        on=flags[-1],
        last_on_index=last_on,
        last_on_ts=bars[last_on].event_ts if last_on is not None else None,
    )


__all__ = ["BB_PERIOD", "BB_STD", "SQUEEZE_WINDOW", "squeeze", "squeeze_flags"]
