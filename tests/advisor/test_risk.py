"""Plan 0118 phase 4: `assess_position` golden values on BTCUSDT 1d.

The fixture is 365 Binance BTCUSDT 1d bars, 2025-06-14..2026-06-13 (last close
64,186.49); the higher timeframe is the same bars resampled to 1w. Golden values
come from the indicator and level code (ATR(14) = 2,318.566..., the clustered
levels); everything downstream of them is asserted as the documented arithmetic
so a wrong formula fails even if the goldens drift together.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from market_analyser.advisor.liquidation import bundled_tiers
from market_analyser.advisor.models import AccountSettings, CloseOnly, PositionInput, PositionRisk
from market_analyser.advisor.risk import FundingPrint, assess_position
from market_analyser.analysis import indicators as ind
from market_analyser.data.resample import resample_ohlcv
from market_analyser.data.types import Bar

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "btcusdt_1d.json"
OPENED_AT = datetime(2026, 3, 1, tzinfo=UTC)
ACCOUNT = AccountSettings(account_equity=10_000.0, risk_pct=1.0)
FUNDING = FundingPrint(
    series_id="binance.funding_rate.BTCUSDT",
    rate=0.0001,
    ts=datetime(2026, 6, 13, tzinfo=UTC),
    interval_hours=8.0,
)
ATR14 = 2318.5661137645775
MARK = 64_186.49


@pytest.fixture(scope="module")
def bars() -> list[Bar]:
    return [Bar(**row) for row in json.loads(FIXTURE.read_text())]


@pytest.fixture(scope="module")
def weekly(bars: list[Bar]) -> list[Bar]:
    return resample_ohlcv(bars, "1w")


def _assess(
    bars: list[Bar],
    weekly: list[Bar],
    *,
    funding: FundingPrint | None = FUNDING,
    opened_at: datetime | None = OPENED_AT,
    **fields: Any,
) -> PositionRisk:
    base: dict[str, Any] = {
        "symbol": "BTCUSDT",
        "venue": "binance_usdm",
        "timeframe": "1d",
        "size": 0.1,
        "leverage": 10.0,
    }
    base.update(fields)
    return assess_position(
        PositionInput.model_validate(base),
        position_id=None,
        opened_at=opened_at,
        bars=bars,
        htf_bars=weekly,
        htf_timeframe="1w",
        account=ACCOUNT,
        tiers=bundled_tiers("binance_usdm", "BTCUSDT"),
        tier_source="bundled",
        funding=funding,
    )


def test_long_golden(bars: list[Bar], weekly: list[Bar]) -> None:
    risk = _assess(bars, weekly, side="long", entry=72_000.0, targets=[80_000.0])

    assert risk.as_of == datetime(2026, 6, 13, tzinfo=UTC)
    assert risk.mark == MARK
    assert risk.notional == pytest.approx(7_200.0, rel=1e-12)
    assert risk.margin == pytest.approx(720.0, rel=1e-12)
    assert risk.atr == ATR14
    # Nearest clustered level below 72,000 (levels: ... 73,724.31 / 70,983 / 65,654.15).
    assert (risk.invalidation, risk.invalidation_source) == (70_983.0, "structure")
    # structure_minus_atr(1.0): 70,983 - 1.0 x ATR.
    assert risk.stop == pytest.approx(70_983.0 - ATR14, rel=1e-12)
    assert (risk.stop_source, risk.stop_rule, risk.stop_trigger) == (
        "rule",
        "structure_minus_atr",
        "touch",
    )
    r = 72_000.0 - (70_983.0 - ATR14)  # 3,335.566...
    assert risk.r_per_unit == pytest.approx(r, rel=1e-12)
    assert risk.stop_distance_atr == pytest.approx(r / ATR14, rel=1e-12)
    assert risk.one_r == pytest.approx(0.1 * r, rel=1e-12)
    assert risk.one_r_pct_equity == pytest.approx(0.1 * r / 10_000.0 * 100.0, rel=1e-12)
    assert risk.current_r == pytest.approx((MARK - 72_000.0) / r, rel=1e-12)
    assert risk.unrealised_pnl == pytest.approx((MARK - 72_000.0) * 0.1, rel=1e-12)
    [target] = risk.targets
    assert (target.price, target.source) == (80_000.0, "owner")
    assert target.r == pytest.approx(8_000.0 / r, rel=1e-12)
    nearest = risk.nearest_structural_target
    assert nearest is not None
    assert (nearest.price, nearest.source) == (73_724.31, "structure")
    assert nearest.r == pytest.approx((73_724.31 - 72_000.0) / r, rel=1e-12)
    assert risk.risk_budget == pytest.approx(100.0, rel=1e-12)
    assert risk.suggested_size == pytest.approx(100.0 / r, rel=1e-12)
    # Binance tier 0: LP = (720 - 7,200) / (0.1 x 0.004 - 0.1) = 6,480 / 0.0996.
    assert risk.liquidation.price == pytest.approx(6_480.0 / 0.0996, rel=1e-12)
    assert (risk.liquidation.basis, risk.liquidation.tier_source) == ("estimate", "bundled")
    assert risk.liquidation.distance_pct == pytest.approx(
        abs(MARK - 6_480.0 / 0.0996) / MARK * 100.0, rel=1e-12
    )
    funding = risk.funding
    assert funding is not None
    assert funding.rate_per_8h == pytest.approx(0.0001, rel=1e-12)
    assert funding.rate_per_day == pytest.approx(0.0003, rel=1e-12)
    assert funding.rate_annualised == pytest.approx(0.1095, rel=1e-12)
    assert funding.cost_per_day == pytest.approx(2.16, rel=1e-12)  # long pays: 0.0003 x 7,200
    assert funding.cost_per_day_pct_equity == pytest.approx(0.0216, rel=1e-12)
    assert (risk.htf_timeframe, risk.htf_trend) == ("1w", "down")
    trailing = risk.trailing
    assert trailing is not None
    # Highest close since 2026-03-01 less 3 x ATR(22), ratcheted (checked by hand
    # with an independent loop over the fixture).
    assert trailing.price == 76_308.15686758119
    assert trailing.active is True
    assert trailing.multiple == 3.0
    assert trailing.adx == 45.653153733102656
    assert trailing.weak_trend is False
    assert risk.flags == ["stop_breached", "rr_below_2", "oversized", "against_htf_trend"]
    assert risk.notes == []


def test_short_golden(bars: list[Bar], weekly: list[Bar]) -> None:
    risk = _assess(bars, weekly, side="short", entry=68_000.0, targets=[60_000.0])

    # Nearest clustered level above 68,000.
    assert (risk.invalidation, risk.invalidation_source) == (70_983.0, "structure")
    assert risk.stop == pytest.approx(70_983.0 + ATR14, rel=1e-12)
    r = 70_983.0 + ATR14 - 68_000.0
    assert risk.r_per_unit == pytest.approx(r, rel=1e-12)
    assert risk.current_r == pytest.approx((68_000.0 - MARK) / r, rel=1e-12)
    assert risk.unrealised_pnl == pytest.approx((68_000.0 - MARK) * 0.1, rel=1e-12)
    [target] = risk.targets
    assert target.r == pytest.approx(8_000.0 / r, rel=1e-12)
    nearest = risk.nearest_structural_target
    assert nearest is not None
    assert nearest.price == 65_654.14666666667
    assert nearest.r == pytest.approx((68_000.0 - 65_654.14666666667) / r, rel=1e-12)
    assert risk.suggested_size == pytest.approx(100.0 / r, rel=1e-12)
    # Binance short tier 0: LP = (680 + 6,800) / (0.1 x 0.004 + 0.1) = 7,480 / 0.1004.
    assert risk.liquidation.price == pytest.approx(7_480.0 / 0.1004, rel=1e-12)
    funding = risk.funding
    assert funding is not None
    assert funding.cost_per_day == pytest.approx(-2.04, rel=1e-12)  # short receives
    assert funding.cost_per_day_pct_equity == pytest.approx(-0.0204, rel=1e-12)
    assert risk.htf_trend == "down"
    trailing = risk.trailing
    assert trailing is not None
    assert trailing.price == 67_797.71078065416
    assert trailing.active is True
    assert risk.flags == ["rr_below_2", "oversized"]


def test_clean_short_has_no_flags(bars: list[Bar], weekly: list[Bar]) -> None:
    # Short at 65,000: invalidation 65,654.15 above, no level below (no structural
    # target), 0.03 under the 0.0336 budget size, with the weekly downtrend.
    risk = _assess(bars, weekly, side="short", entry=65_000.0, size=0.03, leverage=5.0)
    assert risk.invalidation == 65_654.14666666667
    assert risk.nearest_structural_target is None
    assert risk.suggested_size == pytest.approx(100.0 / (65_654.14666666667 + ATR14 - 65_000.0))
    assert risk.flags == []


def test_stop_wide(bars: list[Bar], weekly: list[Bar]) -> None:
    # Owner stop 12,000 above a short's entry = 5.18 ATR > 3; 2x keeps the
    # liquidation (~97,000) beyond the stop.
    risk = _assess(
        bars, weekly, side="short", entry=65_000.0, size=0.003, leverage=2.0, stop=77_000.0
    )
    assert (risk.stop, risk.stop_source) == (77_000.0, "owner")
    assert risk.stop_distance_atr == pytest.approx(12_000.0 / ATR14, rel=1e-12)
    assert risk.flags == ["stop_wide"]


def test_liquidation_before_stop(bars: list[Bar], weekly: list[Bar]) -> None:
    # 25x long: LP = (288 - 7,200) / (0.0004 - 0.1) = 69,397.59 above the stop 68,664.43.
    risk = _assess(bars, weekly, side="long", entry=72_000.0, leverage=25.0)
    liquidation = risk.liquidation.price
    assert liquidation == pytest.approx(6_912.0 / 0.0996, rel=1e-12)
    assert liquidation is not None
    assert risk.stop is not None
    assert liquidation > risk.stop
    assert "liquidation_before_stop" in risk.flags


def test_no_stop(bars: list[Bar], weekly: list[Bar]) -> None:
    # A long at 60,000 has no clustered level below it in this year of bars.
    risk = _assess(bars, weekly, side="long", entry=60_000.0)
    assert risk.invalidation is None
    assert risk.stop is None
    assert (risk.r_per_unit, risk.current_r, risk.suggested_size) == (None, None, None)
    assert risk.flags == ["no_stop", "against_htf_trend"]
    assert risk.notes == ["no clustered level beyond entry on the adverse side"]


def test_close_only_stop_is_the_invalidation(bars: list[Bar], weekly: list[Bar]) -> None:
    risk = _assess(bars, weekly, side="long", entry=72_000.0, stop_rule=CloseOnly())
    assert (risk.stop, risk.stop_trigger, risk.stop_rule) == (70_983.0, "close", "close_only")


def test_owner_invalidation_and_reported_liquidation_win(
    bars: list[Bar], weekly: list[Bar]
) -> None:
    risk = _assess(
        bars,
        weekly,
        side="long",
        entry=72_000.0,
        invalidation=69_000.0,
        reported={"liquidation": 66_000.0},
    )
    assert (risk.invalidation, risk.invalidation_source) == (69_000.0, "owner")
    assert risk.stop == pytest.approx(69_000.0 - ATR14, rel=1e-12)
    assert (risk.liquidation.price, risk.liquidation.basis) == (66_000.0, "exchange_reported")
    assert risk.liquidation.tier_source is None


def test_cross_and_spot_have_no_liquidation_or_carry(bars: list[Bar], weekly: list[Bar]) -> None:
    cross = _assess(bars, weekly, side="long", entry=72_000.0, margin_mode="cross")
    assert cross.liquidation.price is None
    assert cross.liquidation.note is not None
    assert cross.liquidation.note.startswith("cross margin: liquidation depends on the whole")
    spot = _assess(bars, weekly, venue="spot", side="long", entry=72_000.0, leverage=1.0)
    assert spot.liquidation.price is None
    assert spot.liquidation.note is None
    assert spot.funding is None


def test_no_trail_without_opened_at(bars: list[Bar], weekly: list[Bar]) -> None:
    assert _assess(bars, weekly, side="long", entry=72_000.0, opened_at=None).trailing is None


def test_deterministic(bars: list[Bar], weekly: list[Bar]) -> None:
    first = _assess(bars, weekly, side="long", entry=72_000.0, targets=[80_000.0])
    second = _assess(list(bars), list(weekly), side="long", entry=72_000.0, targets=[80_000.0])
    assert first == second


def test_no_lookahead(bars: list[Bar], weekly: list[Bar]) -> None:
    """At bar k-1 the read sees bars[:k] only: the mark is that bar's close and the
    ATR equals the full-series ATR at k-1, so later bars change nothing."""

    k = 300
    risk = _assess(
        bars[:k],
        [w for w in weekly if w.event_ts <= bars[k - 1].event_ts],
        side="long",
        entry=bars[k - 1].close * 1.02,
        opened_at=None,
    )
    assert risk.as_of == bars[k - 1].event_ts
    assert risk.mark == bars[k - 1].close
    assert risk.atr == ind.atr(bars, 14)[k - 1]
