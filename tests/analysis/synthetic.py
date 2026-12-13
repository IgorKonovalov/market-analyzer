"""Synthetic bar builders for the Plan 0119 detector golden tests.

Fixtures reproduce the geometry of a worked example from the private digest,
scaled to round numbers; no source material enters the repository. Paths are
piecewise linear: between anchors the base moves monotonically, open = close
= base, and high / low straddle it by `spread`, so the swing pivots are
exactly the interior anchors and every expected value is computable by hand.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from itertools import pairwise

from market_analyser.data.types import Bar

START = datetime(2025, 1, 1, tzinfo=UTC)


def ts(i: int, timeframe: str = "1d") -> datetime:
    step = timedelta(weeks=1) if timeframe == "1w" else timedelta(days=1)
    return START + step * i


def bar(
    i: int,
    o: float,
    h: float,
    low: float,
    c: float,
    volume: float = 1000.0,
    symbol: str = "TEST",
    timeframe: str = "1d",
) -> Bar:
    return Bar(
        symbol=symbol,
        timeframe=timeframe,
        event_ts=ts(i, timeframe),
        open=o,
        high=h,
        low=low,
        close=c,
        volume=volume,
        source="synthetic",
    )


def path(anchors: Sequence[tuple[int, float]]) -> list[float]:
    """The piecewise-linear base through `anchors` at every bar index."""

    out: list[float] = []
    for i in range(anchors[-1][0] + 1):
        for (x1, p1), (x2, p2) in pairwise(anchors):
            if x1 <= i <= x2:
                out.append(p1 + (p2 - p1) * (i - x1) / (x2 - x1))
                break
    return out


def bars_from_closes(
    closes: Sequence[float],
    spread: float = 1.0,
    volumes: Sequence[float] | None = None,
    symbol: str = "TEST",
    timeframe: str = "1d",
) -> list[Bar]:
    return [
        bar(
            i,
            c,
            c + spread,
            c - spread,
            c,
            volume=volumes[i] if volumes is not None else 1000.0,
            symbol=symbol,
            timeframe=timeframe,
        )
        for i, c in enumerate(closes)
    ]


def bars_from_path(
    anchors: Sequence[tuple[int, float]],
    spread: float = 1.0,
    volumes: Sequence[float] | None = None,
    timeframe: str = "1d",
) -> list[Bar]:
    return bars_from_closes(path(anchors), spread, volumes, timeframe=timeframe)
