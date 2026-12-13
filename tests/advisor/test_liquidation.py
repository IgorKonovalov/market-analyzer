"""Plan 0118 phase 4: isolated liquidation for Binance USDⓈ-M and Bybit UTA.

Done-when "a liquidation fixture matches the Binance calculator within 0.1%":
Binance publishes no isolated worked example. Its FAQ "How to Calculate
Liquidation Price of USDⓈ-M Futures Contracts"
(https://www.binance.com/en/support/faq/detail/b3c689c1f50a44cabb3a84e663b81d93)
works two one-way cross-margin examples through the single formula
`LP = (WB - TMM1 + UPNL1 + cumB - Side*Q*EP) / (Q*MMR - Side*Q)` and states that
isolated mode is the same formula with WB = the isolated wallet balance and
TMM1 = UPNL1 = 0. `test_binance_faq_examples` feeds each example's aggregate
`WB - TMM1 + UPNL1` in as the isolated wallet balance (leverage = notional / that
balance) with the example's own MMR and cum, and expects the FAQ's published
liquidation price within 0.1%. That checks the formula against Binance's own
numbers; it is not a comparison with the web calculator.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Literal

import pytest

from market_analyser.advisor.liquidation import (
    BUNDLED_TIERS,
    build_tiers,
    bundled_tiers,
    isolated_liquidation_price,
    perp_symbol,
    tier_for,
)
from market_analyser.data.types import MarginTier

BINANCE_BTC = BUNDLED_TIERS["binance_usdm"]["BTCUSDT"]
BYBIT_BTC = BUNDLED_TIERS["bybit_uta"]["BTCUSDT"]


def _lp(
    venue: Literal["binance_usdm", "bybit_uta"],
    side: Literal["long", "short"],
    entry: float,
    size: float,
    leverage: float,
    tiers: tuple[MarginTier, ...] | list[MarginTier],
) -> float:
    return isolated_liquidation_price(
        venue=venue, side=side, entry=entry, size=size, leverage=leverage, tiers=tiers
    )


@pytest.mark.parametrize(
    ("size", "entry", "wallet", "mmr", "cum", "published"),
    [
        # ETHUSDT example: WB 1,535,443.01 - TMM1 71,200.81144 + UPNL1 -56,354.57,
        # cumB 135,365.00, MMRB 10%, 3,683.979 ETH long at 1,456.84 -> 1,153.26.
        (3683.979, 1456.84, 1_535_443.01 - 71_200.81144 - 56_354.57, 0.10, 135_365.0, 1153.26),
        # BTCUSDT example: WB 1,535,443.01 - TMM1 356,512.508 + UPNL1 -448,192.89,
        # cumB 16,300, MMRB 2.5%, 109.488 BTC long at 32,481.98 -> 26,316.89.
        (109.488, 32_481.98, 1_535_443.01 - 356_512.508 - 448_192.89, 0.025, 16_300.0, 26_316.89),
    ],
)
def test_binance_faq_examples(
    size: float, entry: float, wallet: float, mmr: float, cum: float, published: float
) -> None:
    leverage = size * entry / wallet  # isolated wallet balance = notional / leverage
    tiers = [MarginTier(notional_floor=0.0, mmr=mmr, maintenance_amount=cum)]
    assert _lp("binance_usdm", "long", entry, size, leverage, tiers) == pytest.approx(
        published, rel=1e-3
    )


class TestBuildTiers:
    def test_maintenance_amount_is_derived_continuous(self) -> None:
        # amount[n] = amount[n-1] + floor[n] * (mmr[n] - mmr[n-1]):
        # 0; 50,000 x 0.001 = 50; 50 + 500,000 x 0.005 = 2,550;
        # 2,550 + 8,000,000 x 0.015 = 122,550 (Binance's published BTCUSDT cums).
        assert [t.maintenance_amount for t in BINANCE_BTC[:4]] == pytest.approx(
            [0.0, 50.0, 2_550.0, 122_550.0], rel=1e-12
        )
        assert BINANCE_BTC[0] == MarginTier(notional_floor=0.0, mmr=0.004, maintenance_amount=0.0)

    def test_maintenance_margin_is_continuous_at_each_floor(self) -> None:
        for low, high in pairwise(BINANCE_BTC):
            floor = high.notional_floor
            below = floor * low.mmr - low.maintenance_amount
            above = floor * high.mmr - high.maintenance_amount
            assert above == pytest.approx(below, rel=1e-9)

    def test_table_must_start_at_zero(self) -> None:
        with pytest.raises(ValueError, match="starts at notional 0"):
            build_tiers([(10.0, 0.01), (100.0, 0.02)])
        with pytest.raises(ValueError, match="starts at notional 0"):
            build_tiers([])


class TestTierFor:
    @pytest.mark.parametrize(
        ("notional", "floor"),
        [
            (0.0, 0.0),
            (49_999.99, 0.0),
            (50_000.0, 50_000.0),  # floors are inclusive
            (499_999.99, 50_000.0),
            (500_000.0, 500_000.0),
            (1e12, 300_000_000.0),  # past the last floor: the last tier
        ],
    )
    def test_boundaries(self, notional: float, floor: float) -> None:
        assert tier_for(BINANCE_BTC, notional).notional_floor == floor


class TestBinanceFormula:
    def test_long_tier_one(self) -> None:
        # 0.05 BTC at 60,000, 10x: notional 3,000 (tier 0: mmr 0.004, cum 0), WB 300.
        # LP = (300 + 0 - 3,000) / (0.05 x 0.004 - 0.05) = -2,700 / -0.0498
        assert _lp("binance_usdm", "long", 60_000.0, 0.05, 10.0, BINANCE_BTC) == pytest.approx(
            2_700.0 / 0.0498, rel=1e-12
        )
        assert _lp("binance_usdm", "long", 60_000.0, 0.05, 10.0, BINANCE_BTC) == pytest.approx(
            54_216.867469879, rel=1e-12
        )

    def test_short_tier_one(self) -> None:
        # Side = -1: LP = (300 + 0 + 3,000) / (0.05 x 0.004 + 0.05) = 3,300 / 0.0502
        assert _lp("binance_usdm", "short", 60_000.0, 0.05, 10.0, BINANCE_BTC) == pytest.approx(
            3_300.0 / 0.0502, rel=1e-12
        )

    def test_second_tier_uses_its_mmr_and_cum(self) -> None:
        # 1 BTC at 60,000, 10x: notional 60,000 (tier 1: mmr 0.005, cum 50), WB 6,000.
        # LP = (6,000 + 50 - 60,000) / (0.005 - 1) = -53,950 / -0.995
        assert _lp("binance_usdm", "long", 60_000.0, 1.0, 10.0, BINANCE_BTC) == pytest.approx(
            53_950.0 / 0.995, rel=1e-12
        )

    def test_clamped_at_zero(self) -> None:
        # 1x long in tier 1: numerator 60,000 + 50 - 60,000 = 50 -> LP = 50 / -0.995 < 0.
        assert _lp("binance_usdm", "long", 60_000.0, 1.0, 1.0, BINANCE_BTC) == 0.0


class TestBybitFormula:
    def test_long_and_short(self) -> None:
        # 0.05 BTC at 60,000, 10x: IM 300, MM = 3,000 x 0.005 - 0 = 15,
        # offset (300 - 15) / 0.05 = 5,700.
        assert _lp("bybit_uta", "long", 60_000.0, 0.05, 10.0, BYBIT_BTC) == pytest.approx(
            54_300.0, rel=1e-12
        )
        assert _lp("bybit_uta", "short", 60_000.0, 0.05, 10.0, BYBIT_BTC) == pytest.approx(
            65_700.0, rel=1e-12
        )

    def test_second_tier_subtracts_mm_deduction(self) -> None:
        # 40 BTC at 60,000 = 2,400,000 notional: tier floor 2,000,000, mmr 0.01,
        # deduction 2,000,000 x (0.01 - 0.005) = 10,000. IM 240,000,
        # MM = 24,000 - 10,000 = 14,000, offset (240,000 - 14,000) / 40 = 5,650.
        assert _lp("bybit_uta", "long", 60_000.0, 40.0, 10.0, BYBIT_BTC) == pytest.approx(
            54_350.0, rel=1e-12
        )


@pytest.mark.parametrize(
    ("entry", "size", "leverage"), [(0.0, 1.0, 10.0), (60_000.0, 0.0, 10.0), (60_000.0, 1.0, 0.5)]
)
def test_rejects_degenerate_inputs(entry: float, size: float, leverage: float) -> None:
    with pytest.raises(ValueError, match="leverage >= 1"):
        _lp("binance_usdm", "long", entry, size, leverage, BINANCE_BTC)


@pytest.mark.parametrize(
    ("symbol", "perp"),
    [
        ("BTCUSDT", "BTCUSDT"),
        ("BTC-USD", "BTCUSDT"),
        ("btcusd", "BTCUSDT"),
        ("ETH/USDC", "ETHUSDT"),
        ("sol", "SOLUSDT"),
    ],
)
def test_perp_symbol(symbol: str, perp: str) -> None:
    assert perp_symbol(symbol) == perp


def test_bundled_tiers_lookup() -> None:
    assert bundled_tiers("binance_usdm", "BTC-USD") is BINANCE_BTC
    assert bundled_tiers("bybit_uta", "BTCUSDT") is BYBIT_BTC
    alt = bundled_tiers("binance_usdm", "DOGEUSDT")
    assert alt is bundled_tiers("bybit_uta", "PEPE-USD")
    assert alt[0] == MarginTier(notional_floor=0.0, mmr=0.01, maintenance_amount=0.0)
