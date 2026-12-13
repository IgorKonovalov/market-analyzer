"""Canonical timeframe registry (Plan 0025 / ADR-0028).

The single source of truth for everything the data layer needs to know about a
timeframe: its **bar duration** (for coverage/gap math) and its **default read
window** (`max_history`; `None` means the tools' own default). The coverage/gap
math, the resampler, the per-source derive-on-read map and the boundary tool
descriptions all read this registry instead of carrying their own literals.

`SUPPORTED_TIMEFRAMES` stays the canonical *set* in `annotations/types.py` (so
the MCP and annotations validators keep their existing import with no new
`annotations → data` dependency); `tests/data/test_timeframes.py` asserts the
registry keys equal that frozenset, so the two views cannot drift (ADR-0028).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

_DAY = timedelta(days=1)

# The OHLCV source vocabulary: membership routing Binance -> Coinbase (ADR-0052,
# ADR-0076). Binance serves every canonical timeframe natively with history to
# listing date; Coinbase serves only 15m/1h/1d natively and derives the coarser
# timeframes on read from its own base (`_COINBASE_RESAMPLED_FROM`).
OhlcvSourceName = Literal["binance", "coinbase"]

# Coinbase's derive-on-read map (Plan 0081 / ADR-0076): the native granularities
# are 15m/1h/1d, so the three coarser canonical timeframes are resampled from a
# Coinbase base (never another venue — single-provenance). 24/7 crypto makes the
# daily base gap-free, so calendar-week / calendar-month bucketing is clean
# (ADR-0028 derive-on-read; ADR-0047 revisited for a gap-free series). Native
# timeframes are absent (→ None) — they are fetched, not derived.
_COINBASE_RESAMPLED_FROM: dict[str, str] = {
    "4h": "1h",
    "1w": "1d",
    "1mo": "1d",
}


@dataclass(frozen=True)
class TimeframeSpec:
    """Everything the data layer needs to know about one canonical timeframe.

    `max_history` is the default read window the chart-read tools fetch when the
    caller gives none; `None` means the tool's own default (daily and coarser)."""

    canonical: str
    bar_duration: timedelta
    max_history: timedelta | None


# Insertion order is cadence-ascending so `supported_timeframes_label()` reads
# naturally (15m, 1h, ...).
_REGISTRY: dict[str, TimeframeSpec] = {
    "15m": TimeframeSpec("15m", timedelta(minutes=15), timedelta(days=60)),
    "1h": TimeframeSpec("1h", timedelta(hours=1), timedelta(days=730)),
    "4h": TimeframeSpec("4h", timedelta(hours=4), timedelta(days=730)),
    "1d": TimeframeSpec("1d", _DAY, None),
    "1w": TimeframeSpec("1w", timedelta(days=7), None),
    # A month is 28-31 days, so `bar_duration` is the maximum month length, read by
    # the coverage/gap math as an upper bound on adjacent-bar spacing (ADR-0047).
    "1mo": TimeframeSpec("1mo", timedelta(days=31), None),
}


def timeframe_spec(tf: str) -> TimeframeSpec:
    """The `TimeframeSpec` for `tf`, or `ValueError` if `tf` is not registered.

    A bad timeframe is a caller bug, not an upstream failure, so it raises
    `ValueError` (consistent with the adapter's input-boundary contract)."""
    try:
        return _REGISTRY[tf]
    except KeyError:
        raise ValueError(
            f"unknown timeframe {tf!r} (known: {sorted(_REGISTRY)})",
        ) from None


def bar_duration(tf: str) -> timedelta:
    """The wall-clock span of one bar at timeframe `tf` (for coverage/gap math)."""
    return timeframe_spec(tf).bar_duration


def max_history(tf: str) -> timedelta | None:
    """The furthest back `tf` bars are available, or `None` when unbounded."""
    return timeframe_spec(tf).max_history


def source_resampled_from(tf: str, source: OhlcvSourceName) -> str | None:
    """The base timeframe `tf` is resampled from *for `source`*, or `None` when
    `source` serves it natively. Binance serves every canonical timeframe natively
    (ADR-0052); Coinbase derives 4h/1w/1mo per `_COINBASE_RESAMPLED_FROM` (ADR-0076)."""
    timeframe_spec(tf)  # raises ValueError for an unregistered timeframe
    if source == "coinbase":
        return _COINBASE_RESAMPLED_FROM.get(tf)
    return None


def registry_timeframes() -> frozenset[str]:
    """Every registered canonical timeframe — must equal `SUPPORTED_TIMEFRAMES`."""
    return frozenset(_REGISTRY)


def supported_timeframes_label() -> str:
    """Comma-separated, cadence-ordered list of supported timeframes for the MCP
    tool descriptions (so the agent-facing docs never carry a hand-maintained
    literal that can drift from the registry)."""
    return ", ".join(sorted(_REGISTRY, key=lambda tf: _REGISTRY[tf].bar_duration))


__all__ = [
    "OhlcvSourceName",
    "TimeframeSpec",
    "bar_duration",
    "max_history",
    "registry_timeframes",
    "source_resampled_from",
    "supported_timeframes_label",
    "timeframe_spec",
]
