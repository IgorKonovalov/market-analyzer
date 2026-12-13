"""Golden, lookahead and determinism tests for `analysis/volatility.py` on BTCUSDT 1d."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from market_analyser.analysis import volatility as vol
from market_analyser.analysis.volatility import RegimeState, VolLevel, VolState
from market_analyser.data.types import Bar

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "btcusdt_1d.json"


@pytest.fixture(scope="module")
def bars() -> list[Bar]:
    return [Bar(**row) for row in json.loads(FIXTURE.read_text())]


def test_golden_last_bar(bars: list[Bar]) -> None:
    assert len(bars) == 365
    ewma = vol.ewma_vol_series(vol.log_returns([b.close for b in bars]))
    atr_pct = vol.atr_pct_series(bars)
    assert ewma[-1] == 0.02310707026497402
    assert atr_pct[-1] == 0.03612233841988521
    assert vol.atr_percentile_series(atr_pct)[-1] == 65.55555555555556
    assert vol.vol_level_series(atr_pct)[-1] is VolLevel.NORMAL
    assert vol.vol_state_series(atr_pct)[-1] is VolState.VOLATILE
    assert vol.regime_label_series(bars)[-1] is RegimeState.DOWN_VOLATILE


def test_golden_bar_200(bars: list[Bar]) -> None:
    ewma = vol.ewma_vol_series(vol.log_returns([b.close for b in bars]))
    atr_pct = vol.atr_pct_series(bars)
    assert ewma[200] == 0.01597730498624634
    assert atr_pct[200] == 0.030950206597282055
    assert vol.atr_percentile_series(atr_pct)[200] == 8.88888888888889
    assert vol.vol_level_series(atr_pct)[200] is VolLevel.LOW
    assert vol.regime_label_series(bars)[200] is RegimeState.SIDEWAYS_QUIET


def test_golden_regime_distribution(bars: list[Bar]) -> None:
    counts = Counter(vol.regime_label_series(bars))
    assert counts == {
        RegimeState.DOWN_VOLATILE: 110,
        RegimeState.SIDEWAYS_QUIET: 103,
        RegimeState.SIDEWAYS_VOLATILE: 47,
        RegimeState.UP_QUIET: 42,
        None: 33,
        RegimeState.DOWN_QUIET: 22,
        RegimeState.UP_VOLATILE: 8,
    }


def test_warmup_runs(bars: list[Bar]) -> None:
    atr_pct = vol.atr_pct_series(bars)
    # ATR(14) needs 14 bars; the rank needs MIN_VOL_SAMPLE defined readings on top.
    assert sum(v is None for v in atr_pct) == 14
    assert sum(v is None for v in vol.vol_state_series(atr_pct)) == 14 + vol.MIN_VOL_SAMPLE - 1
    assert vol.ewma_vol_series(vol.log_returns([b.close for b in bars]))[0] is None


def test_no_lookahead(bars: list[Bar]) -> None:
    cut = 250
    head = bars[:cut]
    assert vol.regime_label_series(head) == vol.regime_label_series(bars)[:cut]
    full_pct = vol.atr_pct_series(bars)
    head_pct = vol.atr_pct_series(head)
    assert head_pct == full_pct[:cut]
    assert vol.atr_percentile_series(head_pct) == vol.atr_percentile_series(full_pct)[:cut]
    assert vol.vol_level_series(head_pct) == vol.vol_level_series(full_pct)[:cut]
    closes = [b.close for b in bars]
    assert (
        vol.ewma_vol_series(vol.log_returns(closes[:cut]))
        == vol.ewma_vol_series(vol.log_returns(closes))[:cut]
    )


def test_deterministic(bars: list[Bar]) -> None:
    assert vol.regime_label_series(bars) == vol.regime_label_series(list(bars))
    atr_pct = vol.atr_pct_series(bars)
    assert vol.atr_percentile_series(atr_pct) == vol.atr_percentile_series(list(atr_pct))


def test_ewma_carries_forward_over_undefined_return() -> None:
    out = vol.ewma_vol_series([None, 0.1, None, 0.0], lam=0.5)
    assert out == [None, 0.1, 0.1, pytest.approx((0.5 * 0.01) ** 0.5)]


def test_matches_forecast_originals_byte_for_byte(bars: list[Bar]) -> None:
    """The salvage is a verbatim port: same outputs as the forecast/ originals.

    Removed with `forecast/` in the next commit; the pinned golden values above carry on.
    """

    from market_analyser.forecast import regime as old_regime
    from market_analyser.forecast import volatility as old_vol

    closes = [b.close for b in bars]
    assert vol.log_returns(closes) == old_vol._log_returns(closes)
    rets = vol.log_returns(closes)
    assert vol.ewma_vol_series(rets) == old_vol._ewma_vol_series(rets, old_vol.DEFAULT_EWMA_LAMBDA)
    assert vol.atr_pct_series(bars) == old_regime._atr_pct_series(bars)
    atr_pct = vol.atr_pct_series(bars)
    assert [s.value if s else None for s in vol.vol_state_series(atr_pct)] == [
        s.value if s else None for s in old_regime._vol_state_series(atr_pct)
    ]
    assert [s.value if s else None for s in vol.regime_label_series(bars)] == [
        s.value if s else None for s in old_regime.build_regime_labels(bars)
    ]
