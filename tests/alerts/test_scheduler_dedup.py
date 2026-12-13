"""Plan 0118 phase 7: scheduler fingerprint dedup, persisted state and severity.

Done-when claims pinned here, driving `WatchScheduler.tick_once(now)` with a fake
clock and seeded bars over a temp-file SQLite (an in-memory database does not
survive `asyncio.to_thread` hopping threads):

- a fire whose fingerprint already fired inside the watch's window bumps
  `repeat_count` / `last_repeat_at` on the stored alert and delivers nothing (no
  bus envelope, no UI-buffer entry); outside the window it is a new alert;
- the evaluator state is persisted, so a new scheduler instance (a restart)
  neither re-fires a held condition nor misses the next crossing;
- the published payload carries the kind's severity (`critical` for
  `position_stop_distance`);
- `indicator_threshold` and `pattern` still fire on the false -> true edge only.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from market_analyser.advisor.models import PositionInput
from market_analyser.alerts.scheduler import WatchScheduler
from market_analyser.alerts.types import Watch
from market_analyser.data.types import Bar, MarketSentimentSample, Quote, SymbolInfo
from market_analyser.events import EventBus
from market_analyser.events.bus import Subscription
from market_analyser.persistence.engine import (
    apply_migrations,
    make_engine,
    make_session_factory,
)
from market_analyser.persistence.repositories.positions import PositionsRepository
from market_analyser.persistence.repositories.watches import (
    AlertsRepository,
    WatchesRepository,
)
from market_analyser.ui_events.buffer import UIEventBuffer

_T0 = datetime(2026, 3, 1, tzinfo=UTC)
_MINUTE = timedelta(minutes=1)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_SYMBOL = "BTCUSDT"


def _bar(i: int, *, close: float, timeframe: str = "1h", spread: float = 0.0) -> Bar:
    step = _HOUR if timeframe == "1h" else _DAY
    return Bar(
        symbol=_SYMBOL,
        timeframe=timeframe,
        event_ts=_T0 + step * i,
        open=close,
        high=close + spread,
        low=close - spread,
        close=close,
        volume=10.0,
        source="fixture",
    )


class _SeededProvider:
    """Serves whatever bars the test last seeded for `(symbol, timeframe)`."""

    def __init__(self) -> None:
        self.bars: dict[tuple[str, str], list[Bar]] = {}

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        return list(self.bars.get((symbol, timeframe), []))

    def get_quote(self, symbol: str, as_of: datetime | None = None) -> Quote:
        raise NotImplementedError

    def search_symbols(self, query: str, as_of: datetime | None = None) -> Sequence[SymbolInfo]:
        raise NotImplementedError

    def get_market_sentiment(
        self,
        market: Literal["crypto"],
        window: str = "current",
        as_of: datetime | None = None,
    ) -> MarketSentimentSample:
        raise NotImplementedError


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(tmp_path / "alerts.sqlite")
    apply_migrations(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def watches(session_factory: sessionmaker[Session]) -> WatchesRepository:
    return WatchesRepository(session_factory)


@pytest.fixture
def alerts(session_factory: sessionmaker[Session]) -> AlertsRepository:
    return AlertsRepository(session_factory)


@pytest.fixture
def positions(session_factory: sessionmaker[Session]) -> PositionsRepository:
    return PositionsRepository(session_factory)


@pytest.fixture
def provider() -> _SeededProvider:
    return _SeededProvider()


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def ui_buffer() -> UIEventBuffer:
    return UIEventBuffer()


def _scheduler(
    watches: WatchesRepository,
    alerts: AlertsRepository,
    provider: _SeededProvider,
    bus: EventBus,
    ui_buffer: UIEventBuffer,
    positions: PositionsRepository | None = None,
) -> WatchScheduler:
    return WatchScheduler(
        watches_repository=watches,
        alerts_repository=alerts,
        provider=provider,
        event_bus=bus,
        ui_event_buffer=ui_buffer,
        positions_repository=positions,
    )


def _level_watch(watches: WatchesRepository, *, cooldown_seconds: int) -> Watch:
    return watches.create(
        symbol=_SYMBOL,
        timeframe="1h",
        kind="level_cross",
        params={"level": 100.0, "cooldown_seconds": cooldown_seconds},
        interval_seconds=60,
        created_at=_T0,
    )


def _drain(subscription: Subscription) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    while not subscription.queue.empty():
        payloads.append(subscription.queue.get_nowait().payload)
    return payloads


def _stored(alerts: AlertsRepository, watch_id: int) -> list[dict[str, Any]]:
    """Stored alert payloads, oldest first."""
    page, _total = alerts.list(watch_id=watch_id, limit=100)
    return [a.payload for a in reversed(page)]


def test_replayed_fire_inside_window_bumps_repeat_count_and_delivers_nothing(
    watches: WatchesRepository,
    alerts: AlertsRepository,
    provider: _SeededProvider,
    bus: EventBus,
    ui_buffer: UIEventBuffer,
) -> None:
    """cooldown 0 lets the evaluator re-fire, so the dedup window is one 1h bar:
    up, down, up, down within four minutes are two alerts and two repeats; the
    next up two hours later is a new alert."""
    watch = _level_watch(watches, cooldown_seconds=0)
    scheduler = _scheduler(watches, alerts, provider, bus, ui_buffer)
    subscription = bus.subscribe()

    async def scenario() -> list[int]:
        delivered: list[int] = []
        for i, (now, price) in enumerate(
            [
                (_T0, 99.0),
                (_T0 + _MINUTE, 101.0),
                (_T0 + _MINUTE * 2, 99.0),
                (_T0 + _MINUTE * 3, 101.0),
                (_T0 + _MINUTE * 4, 99.0),
            ]
        ):
            provider.bars[(_SYMBOL, "1h")] = [_bar(i, close=price)]
            delivered.append(await scheduler.tick_once(now))
        return delivered

    assert asyncio.run(scenario()) == [0, 1, 1, 0, 0]

    published = _drain(subscription)
    assert [p["fingerprint"] for p in published] == [
        "level_cross|BTCUSDT|100|above",
        "level_cross|BTCUSDT|100|below",
    ]
    assert [e.payload["fingerprint"] for e in ui_buffer.snapshot()] == [
        "level_cross|BTCUSDT|100|above",
        "level_cross|BTCUSDT|100|below",
    ]
    stored = _stored(alerts, watch.id)
    assert [(p["fingerprint"], p["repeat_count"], p.get("last_repeat_at")) for p in stored] == [
        ("level_cross|BTCUSDT|100|above", 2, (_T0 + _MINUTE * 3).isoformat()),
        ("level_cross|BTCUSDT|100|below", 2, (_T0 + _MINUTE * 4).isoformat()),
    ]

    async def outside_window() -> int:
        provider.bars[(_SYMBOL, "1h")] = [_bar(9, close=101.0)]
        return await scheduler.tick_once(_T0 + _HOUR * 2)

    assert asyncio.run(outside_window()) == 1
    assert [p["fingerprint"] for p in _drain(subscription)] == ["level_cross|BTCUSDT|100|above"]
    assert len(ui_buffer.snapshot()) == 3
    stored = _stored(alerts, watch.id)
    assert len(stored) == 3
    assert stored[2]["repeat_count"] == 1
    assert stored[2]["fired_at"] == (_T0 + _HOUR * 2).isoformat().replace("+00:00", "Z")
    assert stored[0]["repeat_count"] == 2  # the old alert is not bumped again


def test_restart_neither_duplicates_nor_loses(
    watches: WatchesRepository,
    alerts: AlertsRepository,
    provider: _SeededProvider,
    bus: EventBus,
    ui_buffer: UIEventBuffer,
) -> None:
    watch = _level_watch(watches, cooldown_seconds=3600)
    subscription = bus.subscribe()

    async def before_restart() -> list[int]:
        scheduler = _scheduler(watches, alerts, provider, bus, ui_buffer)
        provider.bars[(_SYMBOL, "1h")] = [_bar(0, close=99.0)]
        armed = await scheduler.tick_once(_T0)
        provider.bars[(_SYMBOL, "1h")] = [_bar(0, close=101.0)]
        fired = await scheduler.tick_once(_T0 + _MINUTE)
        return [armed, fired]

    assert asyncio.run(before_restart()) == [0, 1]
    persisted = watches.get(watch.id)
    assert persisted is not None
    assert persisted.state == {
        "side": "above",
        "last_fired": {"above": (_T0 + _MINUTE).isoformat()},
    }

    async def after_restart() -> list[int]:
        scheduler = _scheduler(watches, alerts, provider, bus, ui_buffer)
        provider.bars[(_SYMBOL, "1h")] = [_bar(1, close=101.0)]
        held = await scheduler.tick_once(_T0 + _MINUTE * 2)
        provider.bars[(_SYMBOL, "1h")] = [_bar(1, close=99.0)]
        crossed = await scheduler.tick_once(_T0 + _MINUTE * 3)
        return [held, crossed]

    assert asyncio.run(after_restart()) == [0, 1]
    assert [p["fingerprint"] for p in _drain(subscription)] == [
        "level_cross|BTCUSDT|100|above",
        "level_cross|BTCUSDT|100|below",
    ]
    assert [p["repeat_count"] for p in _stored(alerts, watch.id)] == [1, 1]


def test_published_payload_carries_the_kind_severity(
    watches: WatchesRepository,
    alerts: AlertsRepository,
    positions: PositionsRepository,
    provider: _SeededProvider,
    bus: EventBus,
    ui_buffer: UIEventBuffer,
) -> None:
    """Two ticks on a 1h ramp from 100 down in steps of 1 (every true range 2,
    ATR(14) == 2.0). At 95 every watch arms; at 91 the price is within 1 x ATR
    of the stop 90, below the level 93 and the close is under 92: all three
    fire on the same tick."""
    position = positions.upsert(
        PositionInput(
            symbol=_SYMBOL,
            venue="spot",
            side="long",
            entry=100.0,
            size=1.0,
            timeframe="1h",
            stop=90.0,
            opened_at=_T0,
        ),
        now=_T0,
    )
    stop_watch = watches.create(
        symbol=_SYMBOL,
        timeframe="1h",
        kind="position_stop_distance",
        params={"position_id": position.id},
        interval_seconds=60,
        created_at=_T0,
    )
    level_watch = watches.create(
        symbol=_SYMBOL,
        timeframe="1h",
        kind="level_cross",
        params={"level": 93.0},
        interval_seconds=60,
        created_at=_T0,
    )
    threshold_watch = watches.create(
        symbol=_SYMBOL,
        timeframe="1h",
        kind="indicator_threshold",
        params={"indicator": "close", "operator": "<", "level": 92.0},
        interval_seconds=60,
        created_at=_T0,
    )
    scheduler = _scheduler(watches, alerts, provider, bus, ui_buffer, positions)
    subscription = bus.subscribe()

    def ramp(low: float) -> list[Bar]:
        closes = [100.0] * 20 + [99.0 - k for k in range(int(99.0 - low) + 1)]
        return [_bar(i, close=c, spread=1.0) for i, c in enumerate(closes)]

    async def scenario() -> list[int]:
        delivered: list[int] = []
        for low in (95.0, 91.0):
            bars = ramp(low)
            provider.bars[(_SYMBOL, "1h")] = bars
            delivered.append(await scheduler.tick_once(bars[-1].event_ts + _HOUR))
        return delivered

    assert asyncio.run(scenario()) == [0, 3]

    by_watch = {p["watch_id"]: p for p in _drain(subscription)}
    assert by_watch[stop_watch.id]["severity"] == "critical"
    assert by_watch[stop_watch.id]["kind"] == "position_stop_distance"
    assert by_watch[level_watch.id]["severity"] == "warning"
    assert by_watch[threshold_watch.id]["severity"] == "info"
    assert len(by_watch) == 3


def test_indicator_threshold_still_edge_fires(
    watches: WatchesRepository,
    alerts: AlertsRepository,
    provider: _SeededProvider,
    bus: EventBus,
    ui_buffer: UIEventBuffer,
) -> None:
    watch = watches.create(
        symbol=_SYMBOL,
        timeframe="1d",
        kind="indicator_threshold",
        params={"indicator": "close", "operator": "<", "level": 100.0},
        interval_seconds=60,
        created_at=_T0,
    )
    scheduler = _scheduler(watches, alerts, provider, bus, ui_buffer)
    subscription = bus.subscribe()
    closes = [105.0, 95.0, 94.0, 105.0, 93.0]

    async def scenario() -> list[int]:
        delivered: list[int] = []
        for n in range(1, len(closes) + 1):
            provider.bars[(_SYMBOL, "1d")] = [
                _bar(i, close=c, timeframe="1d") for i, c in enumerate(closes[:n])
            ]
            delivered.append(await scheduler.tick_once(_T0 + _DAY * n))
        return delivered

    # arm (false), fire, hold (true), re-arm (false), fire
    assert asyncio.run(scenario()) == [0, 1, 0, 0, 1]
    published = _drain(subscription)
    assert [p["condition"] for p in published] == ["close 95 < 100", "close 93 < 100"]
    assert {p["severity"] for p in published} == {"info"}
    assert {p["fingerprint"] for p in published} == {"indicator_threshold|BTCUSDT|100|close<"}
    loaded = watches.get(watch.id)
    assert loaded is not None
    assert loaded.last_state is True
    assert loaded.state == {"result": True}


def test_pattern_still_edge_fires(
    watches: WatchesRepository,
    alerts: AlertsRepository,
    provider: _SeededProvider,
    bus: EventBus,
    ui_buffer: UIEventBuffer,
) -> None:
    watches.create(
        symbol=_SYMBOL,
        timeframe="1d",
        kind="pattern",
        params={"pattern": "doji"},
        interval_seconds=60,
        created_at=_T0,
    )
    scheduler = _scheduler(watches, alerts, provider, bus, ui_buffer)
    subscription = bus.subscribe()

    def candle(i: int, open_: float, high: float, low: float, close: float) -> Bar:
        return Bar(
            symbol=_SYMBOL,
            timeframe="1d",
            event_ts=_T0 + _DAY * i,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=10.0,
            source="fixture",
        )

    # A full-body candle (no doji), then two dojis, then a full body, then a doji.
    shapes = [
        (100.0, 110.0, 100.0, 110.0),
        (110.0, 111.0, 109.0, 110.0),
        (110.0, 111.0, 109.0, 110.0),
        (110.0, 120.0, 110.0, 120.0),
        (120.0, 121.0, 119.0, 120.0),
    ]

    async def scenario() -> list[int]:
        delivered: list[int] = []
        for n in range(1, len(shapes) + 1):
            provider.bars[(_SYMBOL, "1d")] = [candle(i, *s) for i, s in enumerate(shapes[:n])]
            delivered.append(await scheduler.tick_once(_T0 + _DAY * n))
        return delivered

    assert asyncio.run(scenario()) == [0, 1, 0, 0, 1]
    published = _drain(subscription)
    assert {p["fingerprint"] for p in published} == {"pattern|BTCUSDT|-|doji"}
    assert {p["severity"] for p in published} == {"info"}


@pytest.mark.parametrize("timeframe", ["15m", "1h", "1w", "1mo"])
def test_repository_rejects_structure_break_off_4h_1d(
    watches: WatchesRepository, timeframe: str
) -> None:
    with pytest.raises(ValueError, match="structure_break reads 4h or 1d swings"):
        watches.create(
            symbol=_SYMBOL,
            timeframe=timeframe,
            kind="structure_break",
            params={},
            interval_seconds=60,
            created_at=_T0,
        )
    assert watches.list() == []


@pytest.mark.parametrize("timeframe", ["4h", "1d"])
def test_repository_accepts_structure_break_on_4h_1d(
    watches: WatchesRepository, timeframe: str
) -> None:
    watch = watches.create(
        symbol=_SYMBOL,
        timeframe=timeframe,
        kind="structure_break",
        params={},
        interval_seconds=60,
        created_at=_T0,
    )

    assert watch.timeframe == timeframe
    assert watch.state is None
