"""Plan 0118 phase 3: screenshot intake check and `PositionInput` validation.

Done-when "a mismatch fixture produces a warning": a reported notional, margin or
liquidation outside its relative tolerance yields a `ConsistencyWarning` carrying
both numbers; inside tolerance yields none.

Reference position: 0.05 BTCUSDT long at 60,000, 10x isolated on Binance.
notional = 3,000; margin = 300; bundled tier 0 (mmr 0.004, cum 0) gives
LP = (300 - 3,000) / (0.05 x 0.004 - 0.05) = 2,700 / 0.0498.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from pydantic import ValidationError

from market_analyser.advisor.intake import (
    LIQUIDATION_TOLERANCE,
    MARGIN_TOLERANCE,
    NOTIONAL_TOLERANCE,
    consistency_warnings,
    implied_liquidation,
)
from market_analyser.advisor.models import PositionInput, ReportedFigures

LIQ = 2_700.0 / 0.0498


def _position(**overrides: Any) -> PositionInput:
    fields: dict[str, Any] = {
        "symbol": "BTCUSDT",
        "venue": "binance_usdm",
        "side": "long",
        "entry": 60_000.0,
        "size": 0.05,
        "leverage": 10.0,
        "source": "screenshot",
    }
    fields.update(overrides)
    return PositionInput.model_validate(fields)


def test_tolerances() -> None:
    assert (NOTIONAL_TOLERANCE, MARGIN_TOLERANCE, LIQUIDATION_TOLERANCE) == (0.005, 0.01, 0.01)


def test_implied_liquidation() -> None:
    assert implied_liquidation(_position()) == pytest.approx(LIQ, rel=1e-12)
    assert implied_liquidation(_position(margin_mode="cross")) is None
    assert implied_liquidation(_position(venue="spot", leverage=1.0)) is None


def test_matching_figures_give_no_warning() -> None:
    reported = ReportedFigures(notional=3_000.0, margin=300.0, liquidation=54_216.87)
    assert consistency_warnings(_position(reported=reported)) == []


def test_no_reported_figures_give_no_warning() -> None:
    assert consistency_warnings(_position()) == []


def test_inside_tolerance_gives_no_warning() -> None:
    reported = ReportedFigures(
        notional=3_014.0,  # +0.47% < 0.5%
        margin=302.9,  # +0.97% < 1%
        liquidation=LIQ * 1.009,  # +0.9% < 1%
    )
    assert consistency_warnings(_position(reported=reported)) == []


def test_mismatch_yields_warnings_with_exact_numbers() -> None:
    # A dropped/misread digit on each figure.
    reported = ReportedFigures(notional=3_300.0, margin=330.0, liquidation=45_216.87)
    warnings = consistency_warnings(_position(reported=reported))

    assert [w.field for w in warnings] == ["notional", "margin", "liquidation"]
    notional, margin, liquidation = warnings

    assert notional.reported == 3_300.0
    assert notional.computed == 3_000.0
    assert notional.relative_diff == pytest.approx(0.1, rel=1e-12)
    assert notional.tolerance == 0.005
    assert notional.message == (
        "reported notional 3,300.00 differs from 3,000.00 computed from entry 60,000.0 "
        "x size 0.05 by 10.00%; check the extracted entry, size and leverage"
    )

    assert margin.reported == 330.0
    assert margin.computed == 300.0
    assert margin.relative_diff == pytest.approx(0.1, rel=1e-12)
    assert margin.tolerance == 0.01
    assert margin.message == (
        "reported margin 330.00 differs from 300.00 computed from entry 60,000.0 "
        "x size 0.05 at 10x by 10.00%; check the extracted entry, size and leverage"
    )

    assert liquidation.reported == 45_216.87
    assert liquidation.computed == pytest.approx(LIQ, rel=1e-12)
    assert liquidation.relative_diff == pytest.approx((LIQ - 45_216.87) / LIQ, rel=1e-12)
    assert liquidation.tolerance == 0.01
    assert liquidation.message.startswith("reported liquidation 45,216.87 differs from 54,216.87")


def test_only_the_bad_field_is_flagged() -> None:
    reported = ReportedFigures(notional=3_000.0, margin=300.0, liquidation=LIQ * 1.02)
    [warning] = consistency_warnings(_position(reported=reported))
    assert warning.field == "liquidation"
    assert warning.relative_diff == pytest.approx(0.02, rel=1e-9)


def test_spot_and_cross_skip_the_figures_they_lack() -> None:
    # Spot has no margin and no liquidation; cross has no per-position liquidation.
    spot = _position(
        venue="spot", leverage=1.0, reported=ReportedFigures(margin=1.0, liquidation=1.0)
    )
    assert consistency_warnings(spot) == []
    cross = _position(margin_mode="cross", reported=ReportedFigures(liquidation=1.0))
    assert consistency_warnings(cross) == []


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"stop": 61_000.0}, "stop 61000.0 must be below entry 60000.0 for a long"),
        ({"invalidation": 60_000.0}, "invalidation 60000.0 must be below entry"),
        ({"side": "short", "stop": 59_000.0}, "stop 59000.0 must be above entry"),
        ({"targets": [59_000.0]}, "target 59000.0 must be above entry"),
        ({"targets": [60_000.0]}, "target 60000.0 must be above entry"),
        ({"side": "short", "targets": [61_000.0]}, "target 61000.0 must be below entry"),
        ({"stop_rule": {"rule": "fixed"}}, "stop_rule 'fixed' needs a stop price"),
        ({"venue": "spot"}, "a spot position is a long with leverage 1"),
        ({"venue": "spot", "leverage": 1.0, "side": "short"}, "a spot position is a long"),
        ({"timeframe": "7m"}, "unknown timeframe '7m'"),
        ({"opened_at": datetime(2026, 1, 1)}, "opened_at must be timezone-aware"),
        ({"targets": [-1.0]}, "targets must be positive prices"),
        ({"leverage": 0.5}, "greater than or equal to 1"),
    ],
)
def test_position_input_rejects(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _position(**overrides)
