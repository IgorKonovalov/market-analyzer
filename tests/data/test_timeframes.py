"""Plan 0025 phases 1-2: the canonical timeframe registry (`data/timeframes.py`).

The load-bearing test is `test_registry_keys_equal_supported_timeframes` — it is
the enforced invariant ADR-0028 relies on so the two views of the supported set
(the `SUPPORTED_TIMEFRAMES` frozenset in `annotations/types.py` and the registry)
cannot drift without a cross-layer import.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from market_analyser.annotations.types import SUPPORTED_TIMEFRAMES
from market_analyser.data import timeframes as tf


def test_registry_keys_equal_supported_timeframes() -> None:
    # ADR-0028 invariant: the set in annotations/types.py and the registry are two
    # views of one truth. If this fails, widen both together.
    assert tf.registry_timeframes() == SUPPORTED_TIMEFRAMES


@pytest.mark.parametrize(
    ("timeframe", "expected"),
    [
        ("15m", timedelta(minutes=15)),
        ("1h", timedelta(hours=1)),
        ("4h", timedelta(hours=4)),
        ("1d", timedelta(days=1)),
        ("1w", timedelta(days=7)),
        # 1mo's bar_duration is the MAX month length (31d), not an exact step —
        # ADR-0047. The coverage/gap math reads it as an upper bound on spacing.
        ("1mo", timedelta(days=31)),
    ],
)
def test_bar_duration_matches_cadence(timeframe: str, expected: timedelta) -> None:
    assert tf.bar_duration(timeframe) == expected


def test_max_history_caps_intraday_and_unbounds_daily_weekly() -> None:
    assert tf.max_history("15m") == timedelta(days=60)
    assert tf.max_history("1h") == timedelta(days=730)
    # 4h inherits the 1h base's reach.
    assert tf.max_history("4h") == timedelta(days=730)
    assert tf.max_history("1d") is None
    assert tf.max_history("1w") is None
    # 1mo is unbounded like 1d/1w.
    assert tf.max_history("1mo") is None


def test_unknown_timeframe_raises_value_error() -> None:
    with pytest.raises(ValueError, match="unknown timeframe"):
        tf.timeframe_spec("5m")


def test_supported_label_is_cadence_ordered() -> None:
    # Sorted ascending by bar duration so the agent-facing tool docs read naturally.
    assert tf.supported_timeframes_label() == "15m, 1h, 4h, 1d, 1w, 1mo"


# --- Plan 0081 / ADR-0076: the Coinbase per-source seam --------------------------


def test_coinbase_derives_coarse_timeframes_from_its_own_base() -> None:
    # Native granularities (15m/1h/1d) are fetched, not derived.
    for native in ("15m", "1h", "1d"):
        assert tf.source_resampled_from(native, "coinbase") is None
    # The three coarser timeframes derive from a Coinbase base (never another
    # venue): 4h from 1h, 1w and 1mo from 1d.
    assert tf.source_resampled_from("4h", "coinbase") == "1h"
    assert tf.source_resampled_from("1w", "coinbase") == "1d"
    assert tf.source_resampled_from("1mo", "coinbase") == "1d"


def test_coinbase_seam_does_not_disturb_binance() -> None:
    # Binance stays fully native — the Coinbase branch is additive.
    for timeframe in ("15m", "1h", "4h", "1d", "1w", "1mo"):
        assert tf.source_resampled_from(timeframe, "binance") is None
