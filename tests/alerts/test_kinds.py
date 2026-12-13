"""Plan 0118 phase 7 done-when: the stateful alert kinds fire once per crossing.

`alerts.kinds.evaluate_stateful` is pure, so each test threads `Outcome.state`
back into the watch by hand (what the scheduler persists between ticks) and walks
a sequence of looks: a crossing fires exactly once, staying beyond it is silent,
a re-crossing fires once more. Synthetic bars keep the numbers exact (constant
true range 2 gives ATR(14) == 2.0); one structure-break test replays the
365-bar BTCUSDT 1d fixture.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from market_analyser.advisor.models import Position
from market_analyser.alerts.kinds import (
    AlertContext,
    Outcome,
    evaluate_stateful,
    funding_series_id,
)
from market_analyser.alerts.types import (
    SEVERITY_BY_KIND,
    FundingExtremeParams,
    LevelCrossParams,
    PositionStopDistanceParams,
    StructureBreakParams,
    Watch,
    WatchParams,
)
from market_analyser.data.metric_series import MetricPoint
from market_analyser.data.types import Bar

_T0 = datetime(2026, 3, 1, tzinfo=UTC)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_MINUTE = timedelta(minutes=1)
_SYMBOL = "BTCUSDT"
_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "btcusdt_1d.json"


def _watch(
    kind: str, params: WatchParams, *, timeframe: str = "1h", symbol: str = _SYMBOL
) -> Watch:
    return Watch(
        id=1,
        symbol=symbol,
        timeframe=timeframe,
        kind=kind,  # type: ignore[arg-type]
        params=params,
        interval_seconds=60,
        enabled=True,
        last_state=None,
        created_at=_T0,
        state=None,
    )


def _bar(i: int, *, high: float, low: float, close: float, timeframe: str = "1h") -> Bar:
    step = _HOUR if timeframe == "1h" else _DAY
    return Bar(
        symbol=_SYMBOL,
        timeframe=timeframe,
        event_ts=_T0 + step * i,
        open=close,
        high=high,
        low=low,
        close=close,
        volume=10.0,
        source="fixture",
    )


def _ranged(closes: Sequence[float]) -> list[Bar]:
    """1h bars with high/low one point either side of the close: with every
    close step at most 1, each true range is exactly 2, so ATR(14) == 2.0."""
    return [_bar(i, high=c + 1.0, low=c - 1.0, close=c) for i, c in enumerate(closes)]


def _walk(
    watch: Watch,
    looks: Sequence[tuple[Sequence[Bar], datetime, AlertContext]],
) -> list[Outcome]:
    """Evaluate `looks` in order, persisting each outcome's state into the next
    look the way the scheduler does."""
    outcomes: list[Outcome] = []
    for bars, now, context in looks:
        outcome = evaluate_stateful(watch, bars, now=now, context=context)
        outcomes.append(outcome)
        watch = watch.model_copy(update={"state": outcome.state})
    return outcomes


def _state(outcome: Outcome) -> dict[str, Any]:
    assert outcome.state is not None
    return outcome.state


def _fires(outcomes: Sequence[Outcome]) -> list[bool]:
    return [o.fire for o in outcomes]


# --------------------------------------------------------------------------- #
# Shared                                                                        #
# --------------------------------------------------------------------------- #


def test_severity_by_kind() -> None:
    assert SEVERITY_BY_KIND == {
        "indicator_threshold": "info",
        "pattern": "info",
        "level_cross": "warning",
        "structure_break": "warning",
        "position_stop_distance": "critical",
        "funding_extreme": "warning",
    }


def test_naive_now_is_rejected() -> None:
    watch = _watch("level_cross", LevelCrossParams(level=100.0))
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_stateful(watch, _ranged([99.0]), now=datetime(2026, 3, 1), context=AlertContext())


# --------------------------------------------------------------------------- #
# level_cross                                                                   #
# --------------------------------------------------------------------------- #


def _price_looks(
    prices: Sequence[float], times: Sequence[datetime] | None = None
) -> list[tuple[Sequence[Bar], datetime, AlertContext]]:
    """One look per live price: the forming bar's close is the price."""
    stamps = times if times is not None else [_T0 + _MINUTE * i for i in range(len(prices))]
    return [
        ([_bar(0, high=p, low=p, close=p)], now, AlertContext())
        for p, now in zip(prices, stamps, strict=True)
    ]


def test_level_cross_fresh_watch_arms_without_firing() -> None:
    watch = _watch("level_cross", LevelCrossParams(level=100.0))

    (outcome,) = _walk(watch, _price_looks([101.0]))

    assert outcome.fire is False
    assert outcome.state == {"side": "above", "last_fired": {}}


def test_level_cross_fresh_watch_inside_band_arms_on_first_exit() -> None:
    """Starting inside the band records no side; the first exit records one
    and does not fire (there was no previous side to cross from)."""
    watch = _watch("level_cross", LevelCrossParams(level=100.0))

    outcomes = _walk(watch, _price_looks([100.2, 101.0, 99.0]))

    assert _fires(outcomes) == [False, False, True]
    assert outcomes[0].state == {"side": None, "last_fired": {}}
    assert outcomes[1].state == {"side": "above", "last_fired": {}}


def test_level_cross_fires_once_on_crossing_and_once_on_recrossing() -> None:
    watch = _watch("level_cross", LevelCrossParams(level=100.0))

    outcomes = _walk(watch, _price_looks([99.0, 101.0, 102.0, 99.0, 98.0]))

    assert _fires(outcomes) == [False, True, False, True, False]
    up = outcomes[1]
    assert up.values == {"price": 101.0, "level": 100.0, "band": 0.5}
    assert up.condition == "price 101 above 100 (band +/-0.5)"
    assert up.fingerprint == "level_cross|BTCUSDT|100|above"
    assert up.state == {"side": "above", "last_fired": {"above": (_T0 + _MINUTE).isoformat()}}
    down = outcomes[3]
    assert down.fingerprint == "level_cross|BTCUSDT|100|below"
    assert _state(down)["last_fired"] == {
        "above": (_T0 + _MINUTE).isoformat(),
        "below": (_T0 + _MINUTE * 3).isoformat(),
    }


def test_level_cross_hysteresis_band_suppresses_a_wiggle() -> None:
    """Band = 0.5% of 100 = 0.5: prints at 100.4 / 99.6 never clear it."""
    watch = _watch("level_cross", LevelCrossParams(level=100.0))

    outcomes = _walk(watch, _price_looks([99.0, 100.4, 99.6, 100.4, 99.6, 101.0]))

    assert _fires(outcomes) == [False, False, False, False, False, True]
    assert [_state(o)["side"] for o in outcomes] == [
        "below",
        "below",
        "below",
        "below",
        "below",
        "above",
    ]


def test_level_cross_atr_band_replaces_the_pct_band() -> None:
    """hysteresis_atr=1 on bars with ATR(14) == 2.0: from below (97), a print at
    101.5 sits inside the 2-point band (it would clear the 0.5% band), 102.5
    clears it."""
    watch = _watch("level_cross", LevelCrossParams(level=100.0, hysteresis_atr=1.0))
    history = _ranged([90.0] * 20)

    def look(price: float, i: int) -> tuple[Sequence[Bar], datetime, AlertContext]:
        return (
            [*history, _bar(20, high=price, low=price, close=price)],
            _T0 + _MINUTE * i,
            (AlertContext()),
        )

    outcomes = _walk(watch, [look(97.0, 0), look(101.5, 1), look(102.5, 2)])

    assert _fires(outcomes) == [False, False, True]
    assert outcomes[2].values == {"price": 102.5, "level": 100.0, "band": 2.0}


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        ("above", [False, True, False, True]),
        ("below", [False, False, True, False]),
        ("either", [False, True, True, True]),
    ],
)
def test_level_cross_direction_filter(direction: str, expected: list[bool]) -> None:
    watch = _watch(
        "level_cross",
        LevelCrossParams(level=100.0, direction=direction, cooldown_seconds=0),  # type: ignore[arg-type]
    )

    outcomes = _walk(watch, _price_looks([99.0, 101.0, 99.0, 101.0]))

    assert _fires(outcomes) == expected


def test_level_cross_cooldown_blocks_refire_inside_window_and_allows_after() -> None:
    watch = _watch("level_cross", LevelCrossParams(level=100.0, cooldown_seconds=3600))
    times = [
        _T0,
        _T0 + _MINUTE,  # up: fires
        _T0 + _MINUTE * 2,  # down: first down fire, fires
        _T0 + _MINUTE * 3,  # up again 2 min after the last up fire: held
        _T0 + _MINUTE * 4,  # down again 2 min after the last down fire: held
        _T0 + _HOUR * 2,  # up, 2h after the last up fire: fires
    ]

    outcomes = _walk(watch, _price_looks([99.0, 101.0, 99.0, 101.0, 99.0, 101.0], times))

    assert _fires(outcomes) == [False, True, True, False, False, True]
    # A held fire leaves the last fire time alone; the side still moves.
    assert outcomes[3].state == {
        "side": "above",
        "last_fired": {
            "above": (_T0 + _MINUTE).isoformat(),
            "below": (_T0 + _MINUTE * 2).isoformat(),
        },
    }
    assert _state(outcomes[5])["last_fired"]["above"] == (_T0 + _HOUR * 2).isoformat()


# --------------------------------------------------------------------------- #
# structure_break                                                               #
# --------------------------------------------------------------------------- #

_FLAT = (101.0, 99.0, 100.0)

# (high, low, close) per 1d bar. Bar 5 is a swing high at 110 (3/3 wings),
# confirmed at bar 8; bar 9 closes above it; bar 10 holds above; bar 11 falls
# back inside; bar 12 closes above 110 again (same pivot: silent). Bar 10 is a
# new swing high at 114, confirmed at bar 13; bar 14 closes above it.
_UP_SERIES: list[tuple[float, float, float]] = [
    _FLAT,
    _FLAT,
    _FLAT,
    _FLAT,
    _FLAT,
    (110.0, 99.0, 100.0),
    _FLAT,
    _FLAT,
    _FLAT,
    (113.0, 99.0, 112.0),
    (114.0, 99.0, 113.0),
    (105.0, 99.0, 100.0),
    (111.5, 99.0, 111.0),
    (105.0, 99.0, 100.0),
    (116.0, 99.0, 115.0),
]

# Bar 5 is a swing low at 90, confirmed at bar 8; bar 9 closes below it.
_DOWN_SERIES: list[tuple[float, float, float]] = [
    _FLAT,
    _FLAT,
    _FLAT,
    _FLAT,
    _FLAT,
    (101.0, 90.0, 100.0),
    _FLAT,
    _FLAT,
    _FLAT,
    (101.0, 87.0, 88.0),
    (101.0, 86.0, 87.0),
]


def _daily(series: Sequence[tuple[float, float, float]]) -> list[Bar]:
    return [_bar(i, high=h, low=lo, close=c, timeframe="1d") for i, (h, lo, c) in enumerate(series)]


def _closing_looks(
    bars: Sequence[Bar], first_last_index: int
) -> list[tuple[Sequence[Bar], datetime, AlertContext]]:
    """One look per bar close from `first_last_index` on: bars[0..=i] with
    `now` at bar i's close."""
    return [
        (bars[: i + 1], bars[i].event_ts + _DAY, AlertContext())
        for i in range(first_last_index, len(bars))
    ]


def test_structure_break_fires_once_per_pivot() -> None:
    bars = _daily(_UP_SERIES)
    watch = _watch("structure_break", StructureBreakParams(), timeframe="1d")

    outcomes = _walk(watch, _closing_looks(bars, 8))  # looks at bars 8..14

    # bar:            8      9     10     11     12     13     14
    assert _fires(outcomes) == [False, True, False, False, False, False, True]
    first = outcomes[1]
    assert first.values == {
        "close": 112.0,
        "pivot_price": 110.0,
        "pivot_ts": bars[5].event_ts.timestamp(),
        "confirmed_ts": bars[8].event_ts.timestamp(),
    }
    assert first.fingerprint == "structure_break|BTCUSDT|110|up"
    assert first.condition == (
        f"1d close 112 above the swing high 110 (pivot {bars[5].event_ts.isoformat()}, "
        f"confirmed {bars[8].event_ts.isoformat()})"
    )
    second = outcomes[6]
    assert second.values == {
        "close": 115.0,
        "pivot_price": 114.0,
        "pivot_ts": bars[10].event_ts.timestamp(),
        "confirmed_ts": bars[13].event_ts.timestamp(),
    }
    assert second.fingerprint == "structure_break|BTCUSDT|114|up"


def test_structure_break_reads_only_closed_bars() -> None:
    """Bar 9 closing above the pivot fires at its close, not while it forms."""
    bars = _daily(_UP_SERIES[:10])
    watch = _watch("structure_break", StructureBreakParams(), timeframe="1d")
    forming = bars[9].event_ts + timedelta(hours=12)

    outcomes = _walk(
        watch,
        [
            (bars[:9], bars[8].event_ts + _DAY, AlertContext()),
            (bars, forming, AlertContext()),
            (bars, bars[9].event_ts + _DAY, AlertContext()),
        ],
    )

    assert _fires(outcomes) == [False, False, True]


def test_structure_break_fresh_watch_arms_on_an_already_broken_pivot() -> None:
    bars = _daily(_UP_SERIES)
    watch = _watch("structure_break", StructureBreakParams(), timeframe="1d")

    outcomes = _walk(watch, _closing_looks(bars, 9))  # first look: bar 9 already beyond 110

    # bar:            9      10     11     12     13     14
    assert _fires(outcomes) == [False, False, False, False, False, True]
    assert outcomes[0].state == {"up": bars[5].event_ts.isoformat()}


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        ("down", [False, True, False]),
        ("either", [False, True, False]),
        ("up", [False, False, False]),
    ],
)
def test_structure_break_down_and_direction_filter(direction: str, expected: list[bool]) -> None:
    bars = _daily(_DOWN_SERIES)
    watch = _watch(
        "structure_break",
        StructureBreakParams(direction=direction),  # type: ignore[arg-type]
        timeframe="1d",
    )

    outcomes = _walk(watch, _closing_looks(bars, 8))  # looks at bars 8..10

    assert _fires(outcomes) == expected
    if direction != "up":
        assert outcomes[1].values == {
            "close": 88.0,
            "pivot_price": 90.0,
            "pivot_ts": bars[5].event_ts.timestamp(),
            "confirmed_ts": bars[8].event_ts.timestamp(),
        }
        assert outcomes[1].fingerprint == "structure_break|BTCUSDT|90|down"


@pytest.mark.parametrize("timeframe", ["15m", "1h", "1w", "1mo"])
def test_structure_break_watch_rejects_timeframes_other_than_4h_1d(timeframe: str) -> None:
    with pytest.raises(ValidationError, match="structure_break reads 4h or 1d swings"):
        _watch("structure_break", StructureBreakParams(), timeframe=timeframe)


def test_structure_break_on_the_btc_fixture_fires_each_pivot_once_after_confirmation() -> None:
    """Replay the 365-bar BTCUSDT 1d fixture close by close from bar 201 (the
    phase 7 smoke). Every fire names a distinct pivot, the pivot confirmed on
    an earlier bar than the one that fires, and the fire count matches the
    smoke recorded in the plan's Implementation log (14)."""
    bars = [Bar(**row) for row in json.loads(_FIXTURE.read_text())]
    watch = _watch("structure_break", StructureBreakParams(), timeframe="1d")

    outcomes = _walk(watch, _closing_looks(bars, 201))
    fires = [(i + 201, o) for i, o in enumerate(outcomes) if o.fire]

    assert len(fires) == 14
    fingerprints = [o.fingerprint for _, o in fires]
    assert len(set(fingerprints)) == len(fingerprints)
    for index, outcome in fires:
        confirmed = outcome.values["confirmed_ts"]
        assert outcome.values["pivot_ts"] < confirmed < bars[index].event_ts.timestamp()


# --------------------------------------------------------------------------- #
# position_stop_distance                                                        #
# --------------------------------------------------------------------------- #


def _position(
    *, symbol: str = _SYMBOL, status: str = "open", stop: float = 90.0, **extra: Any
) -> Position:
    return Position(
        id=7,
        symbol=symbol,
        venue="spot",
        side="long",
        entry=100.0,
        size=1.0,
        timeframe="1h",
        stop=stop,
        opened_at=_T0,
        updated_at=_T0,
        status=status,  # type: ignore[arg-type]
        **extra,
    )


def _toward(mark: float) -> list[Bar]:
    """20 bars at 100, then down in steps of at most 1 to `mark`: every true
    range is 2, so ATR(14) == 2.0 and the last close is the mark."""
    closes = [100.0] * 20
    while closes[-1] - mark > 1.0:
        closes.append(closes[-1] - 1.0)
    closes.append(mark)
    return _ranged(closes)


def _mark_looks(
    marks: Sequence[float], position: Position | None
) -> list[tuple[Sequence[Bar], datetime, AlertContext]]:
    return [
        (_toward(m), _T0 + _HOUR * 40 + _MINUTE * i, AlertContext(position=position))
        for i, m in enumerate(marks)
    ]


def test_position_stop_distance_fires_on_entry_rearms_after_leaving() -> None:
    """Stop 90, threshold 1 x ATR(14) = 2: the zone is a mark at or below 92."""
    watch = _watch("position_stop_distance", PositionStopDistanceParams(position_id=7))

    outcomes = _walk(watch, _mark_looks([95.0, 93.0, 91.5, 91.0, 95.0, 91.5], _position()))

    assert _fires(outcomes) == [False, False, True, False, False, True]
    assert [o.state for o in outcomes] == [
        {"in_zone": False},
        {"in_zone": False},
        {"in_zone": True},
        {"in_zone": True},
        {"in_zone": False},
        {"in_zone": True},
    ]
    entry = outcomes[2]
    assert entry.values == {"price": 91.5, "stop": 90.0, "distance": 1.5, "threshold": 2.0}
    assert entry.condition == "price 91.5 is 1.5 from the stop 90 (threshold 2)"
    assert entry.fingerprint == "position_stop_distance|BTCUSDT|90|stop"


def test_position_stop_distance_fires_on_first_look_when_already_in_zone() -> None:
    watch = _watch("position_stop_distance", PositionStopDistanceParams(position_id=7))

    outcomes = _walk(watch, _mark_looks([91.0, 91.0], _position()))

    assert _fires(outcomes) == [True, False]


@pytest.mark.parametrize(
    ("params", "fire", "threshold"),
    [
        (PositionStopDistanceParams(position_id=7, within_atr=2.0), True, 4.0),
        (PositionStopDistanceParams(position_id=7, within_atr=1.0), False, 2.0),
        # within_pct wins over within_atr when set: 1% of 93 = 0.93, 5% = 4.65.
        (PositionStopDistanceParams(position_id=7, within_atr=2.0, within_pct=1.0), False, 0.93),
        (PositionStopDistanceParams(position_id=7, within_atr=1.0, within_pct=5.0), True, 4.65),
    ],
)
def test_position_stop_distance_atr_vs_pct_threshold(
    params: PositionStopDistanceParams, fire: bool, threshold: float
) -> None:
    """Mark 93 is 3 from the stop 90."""
    watch = _watch("position_stop_distance", params)

    (outcome,) = _walk(watch, _mark_looks([93.0], _position()))

    assert outcome.fire is fire
    assert outcome.values["distance"] == 3.0
    assert outcome.values["threshold"] == threshold


def test_position_stop_distance_closed_or_missing_position_never_fires() -> None:
    watch = _watch("position_stop_distance", PositionStopDistanceParams(position_id=7))

    closed = _walk(watch, _mark_looks([91.0], _position(status="closed")))
    missing = _walk(watch, _mark_looks([91.0], None))

    for (outcome,) in (closed, missing):
        assert outcome.fire is False
        assert outcome.state == {"in_zone": False}
        assert outcome.condition == "position 7 is not open"


def test_position_stop_distance_symbol_mismatch_never_fires() -> None:
    watch = _watch("position_stop_distance", PositionStopDistanceParams(position_id=7))

    (outcome,) = _walk(watch, _mark_looks([91.0], _position(symbol="ETHUSDT")))

    assert outcome.fire is False
    assert outcome.state == {"in_zone": False}
    assert outcome.condition == "position 7 is on ETHUSDT"


# --------------------------------------------------------------------------- #
# funding_extreme                                                               #
# --------------------------------------------------------------------------- #

_FUNDING_ID = "binance.funding_rate.BTCUSDT"
_PRINT_SECONDS = 8 * 3600


def _prints(values: Sequence[float], *, start: datetime = _T0) -> list[MetricPoint]:
    base = int(start.timestamp())
    return [
        MetricPoint(series_id=_FUNDING_ID, ts=base + i * _PRINT_SECONDS, value=v)
        for i, v in enumerate(values)
    ]


def _funding_looks(
    histories: Sequence[Sequence[float]],
) -> list[tuple[Sequence[Bar], datetime, AlertContext]]:
    """One look per history, `now` at that history's latest print."""
    looks: list[tuple[Sequence[Bar], datetime, AlertContext]] = []
    for values in histories:
        points = _prints(values)
        now = datetime.fromtimestamp(points[-1].ts, tz=UTC)
        looks.append(([], now, AlertContext(funding=points)))
    return looks


def test_funding_series_id_maps_to_the_usdt_perp() -> None:
    assert funding_series_id("BTCUSDT") == _FUNDING_ID
    assert funding_series_id("BTC-USD") == _FUNDING_ID


def test_funding_extreme_fires_once_on_entering_each_zone() -> None:
    """40 flat prints of 1bp, then: a 10bp spike (high, fires), a higher print
    (still high, silent), back to 1bp (neutral), -5bp (low, fires), 12bp (high
    again, fires)."""
    flat = [0.0001] * 40
    histories = [
        flat,
        [*flat, 0.0010],
        [*flat, 0.0010, 0.0011],
        [*flat, 0.0010, 0.0011, 0.0001],
        [*flat, 0.0010, 0.0011, 0.0001, -0.0005],
        [*flat, 0.0010, 0.0011, 0.0001, -0.0005, 0.0012],
    ]
    watch = _watch("funding_extreme", FundingExtremeParams(), timeframe="1h")

    outcomes = _walk(watch, _funding_looks(histories))

    assert _fires(outcomes) == [False, True, False, False, True, True]
    assert [o.state for o in outcomes] == [
        {"zone": None},
        {"zone": "high"},
        {"zone": "high"},
        {"zone": None},
        {"zone": "low"},
        {"zone": "high"},
    ]
    high = outcomes[1]
    assert high.values == {"funding_rate": 0.0010, "percentile_rank": 100.0 * 40.5 / 41}
    assert high.fingerprint == "funding_extreme|BTCUSDT|95|high"
    assert high.condition == "funding 0.001 at the 98.8th percentile of 41 prints over 90d"
    low = outcomes[4]
    assert low.values == {"funding_rate": -0.0005, "percentile_rank": 100.0 * 0.5 / 44}
    assert low.fingerprint == "funding_extreme|BTCUSDT|95|low"


def test_funding_extreme_fresh_watch_arms_in_an_extreme() -> None:
    spiked = [*([0.0001] * 40), 0.0010]
    watch = _watch("funding_extreme", FundingExtremeParams(), timeframe="1h")

    outcomes = _walk(watch, _funding_looks([spiked, spiked]))

    assert _fires(outcomes) == [False, False]
    assert outcomes[0].state == {"zone": "high"}


def test_funding_extreme_thin_first_look_stays_unarmed() -> None:
    """A fresh watch whose first look lacks 30 prints keeps no state, so the next
    look (now with enough prints, latest already extreme) arms instead of firing."""
    thin = [0.0001] * 29
    spiked = [*([0.0001] * 40), 0.0010]
    watch = _watch("funding_extreme", FundingExtremeParams(), timeframe="1h")

    outcomes = _walk(watch, _funding_looks([thin, spiked]))

    assert _fires(outcomes) == [False, False]
    assert outcomes[0].state is None
    assert outcomes[1].state == {"zone": "high"}


def test_funding_extreme_needs_thirty_prints_in_the_window() -> None:
    """29 prints inside the 90-day window plus 5 older ones: still 29."""
    old = _prints([0.0001] * 5, start=_T0 - timedelta(days=200))
    recent = _prints([*([0.0001] * 28), 0.0010])
    now = datetime.fromtimestamp(recent[-1].ts, tz=UTC)
    watch = _watch("funding_extreme", FundingExtremeParams(), timeframe="1h").model_copy(
        update={"state": {"zone": None}}
    )

    outcome = evaluate_stateful(watch, [], now=now, context=AlertContext(funding=[*old, *recent]))

    assert outcome.fire is False
    assert outcome.condition == "29 funding prints in the window (need 30)"
    assert outcome.values == {}
    assert outcome.state == {"zone": None}


@pytest.mark.parametrize(
    ("values", "rank"),
    [
        ([0.0001] * 40, 50.0),
        # 20 at 1bp then 20 at 3bp, latest 3bp: 20 below, 20 tied -> (20 + 10) / 40.
        ([*([0.0001] * 20), *([0.0003] * 20)], 75.0),
    ],
)
def test_funding_extreme_ties_read_at_mid_rank_not_extreme(
    values: list[float], rank: float
) -> None:
    watch = _watch("funding_extreme", FundingExtremeParams(), timeframe="1h").model_copy(
        update={"state": {"zone": None}}
    )

    (outcome,) = _walk(watch, _funding_looks([values]))

    assert outcome.fire is False
    assert outcome.values["percentile_rank"] == rank
    assert outcome.state == {"zone": None}
