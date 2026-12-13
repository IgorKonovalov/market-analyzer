"""Plan 0006 phase 4 done-when: the production MCP tools work end-to-end.

Covers:
- `get_ohlcv` returns cached bars to an MCP client connected with the MCP bearer.
- The `ping` tool from phase 1 is no longer registered.
- Individual always-on tools are registered, and the fully-wired toolset is
  exactly the expected roster (Plan 0035 phase 7; trimmed to the lean surface by
  Plan 0118).

These tests use a real uvicorn server on an ephemeral loopback port so the
Streamable HTTP transport's chunked-body + POST-Accept semantics are exercised
the way Claude Desktop would exercise them.
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import anyio
import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ListToolsRequest, ListToolsResult

from market_analyser.api.app import create_app
from market_analyser.api.mcp_app import create_mcp_components
from market_analyser.api.mcp_secret import load_or_generate_mcp_secret
from market_analyser.data.types import (
    Bar,
    MarketSentimentSample,
    Quote,
    SymbolInfo,
)
from market_analyser.events import EventBus
from market_analyser.persistence.annotations_repository import AnnotationsRepository
from market_analyser.persistence.engine import (
    apply_migrations,
    make_engine,
    make_session_factory,
)
from market_analyser.persistence.repositories.metric_points import MetricPointsRepository
from market_analyser.persistence.repositories.watches import (
    AlertsRepository,
    WatchesRepository,
)
from market_analyser.ui_events.buffer import UIEventBuffer

RENDERER_SECRET = "renderer-test-secret"


def _sample_bar(day: int = 15) -> Bar:
    return Bar(
        symbol="AAPL",
        timeframe="1d",
        event_ts=datetime(2024, 4, day, tzinfo=UTC),
        open=100.0,
        high=102.0,
        low=99.0,
        close=101.0,
        volume=1_000_000.0,
        source="yahoo",
    )


class _BarsProvider:
    """Stub provider that returns a pre-seeded list of bars on get_ohlcv."""

    def __init__(self, bars: Sequence[Bar]) -> None:
        self.bars = list(bars)
        self.calls: list[dict[str, object]] = []

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        self.calls.append(
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "start": start,
                "end": end,
                "as_of": as_of,
            },
        )
        return self.bars

    def get_quote(self, symbol: str, as_of: datetime | None = None) -> Quote:
        raise NotImplementedError

    def search_symbols(self, query: str, as_of: datetime | None = None) -> Sequence[SymbolInfo]:
        raise NotImplementedError

    def get_market_sentiment(
        self, market: str, window: str = "current", as_of: datetime | None = None
    ) -> MarketSentimentSample:
        raise NotImplementedError


@pytest.fixture
def mcp_secret_path(tmp_path: Path) -> Path:
    return tmp_path / "mcp-secret.json"


@pytest.fixture
def mcp_secret(mcp_secret_path: Path) -> str:
    return load_or_generate_mcp_secret(mcp_secret_path)


@pytest.fixture
def provider() -> _BarsProvider:
    return _BarsProvider(bars=[_sample_bar()])


@pytest.fixture
def annotations_repo() -> Iterator[AnnotationsRepository]:
    engine = make_engine(":memory:")
    apply_migrations(engine)
    yield AnnotationsRepository(make_session_factory(engine))
    engine.dispose()


@pytest.fixture
def app(
    mcp_secret: str,
    provider: _BarsProvider,
    annotations_repo: AnnotationsRepository,
) -> FastAPI:
    return create_app(
        secret=RENDERER_SECRET,
        mcp_secret=mcp_secret,
        provider=provider,
        annotations_repository=annotations_repo,
    )


@pytest.fixture
def live_server(app: FastAPI) -> Iterator[str]:
    """Run the FastAPI app under uvicorn on an ephemeral loopback port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, log_level="error", access_log=False)
    server = uvicorn.Server(config)

    def _run() -> None:
        asyncio.run(server.serve(sockets=[sock]))

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2)
        raise RuntimeError("uvicorn server failed to start within 5s")
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@asynccontextmanager
async def _mcp_session(url: str, bearer: str) -> AsyncIterator[ClientSession]:
    async with (
        httpx.AsyncClient(
            headers={"Authorization": f"Bearer {bearer}"},
            timeout=httpx.Timeout(30.0),
        ) as http_client,
        streamable_http_client(
            f"{url}/mcp",
            http_client=http_client,
        ) as (read_stream, write_stream, _get_session_id),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        yield session


def test_get_ohlcv_returns_structured_response_with_bars(live_server: str, mcp_secret: str) -> None:
    """get_ohlcv returns the Plan 0013 `{bars, partial_reason, message}` shape
    (no longer a bare list); bars match the cached set, partial_reason is null."""

    async def _run() -> dict[str, object]:
        async with _mcp_session(live_server, mcp_secret) as session:
            result = await session.call_tool(
                "get_ohlcv",
                {
                    "symbol": "AAPL",
                    "timeframe": "1d",
                    "start": "2024-04-01T00:00:00+00:00",
                    "end": "2024-05-01T00:00:00+00:00",
                },
            )
            assert not result.isError, f"get_ohlcv errored: {result.content}"
            assert result.structuredContent is not None
            return dict(result.structuredContent)

    payload = asyncio.run(_run())
    assert payload["partial_reason"] is None
    assert payload["message"] is None
    bars = payload["bars"]
    assert isinstance(bars, list)
    assert len(bars) >= 1
    first = bars[0]
    assert isinstance(first, dict)
    assert first["symbol"] == "AAPL"
    assert first["timeframe"] == "1d"
    assert first["source"] == "yahoo"


def test_get_ohlcv_description_advertises_fetch_on_miss(live_server: str, mcp_secret: str) -> None:
    """The agent reads the tool description to decide whether get_ohlcv can
    populate the cache (ADR-0015). Plan 0013 done-when: it must NOT say "from the
    local cache" (the wording that made the agent treat it as cache-only) and
    MUST mention fetching + a cache miss."""

    async def _run() -> str:
        async with _mcp_session(live_server, mcp_secret) as session:
            tools = await session.list_tools()
            tool = next(t for t in tools.tools if t.name == "get_ohlcv")
            return tool.description or ""

    description = asyncio.run(_run())
    assert "from the local cache" not in description
    assert "fetch" in description
    assert "miss" in description


def test_ping_tool_no_longer_registered(live_server: str, mcp_secret: str) -> None:
    """Phase 1's walking-skeleton ping is gone; the production tools are present."""

    async def _run() -> set[str]:
        async with _mcp_session(live_server, mcp_secret) as session:
            result = await session.list_tools()
            return {t.name for t in result.tools}

    tool_names = asyncio.run(_run())
    assert "ping" not in tool_names
    assert "get_ohlcv" in tool_names


def test_detect_levels_tool_is_registered(live_server: str, mcp_secret: str) -> None:
    """`detect_levels` (Plan 0051) is wired in `create_mcp_components` (needs only
    the always-present provider + event bus); a forgotten registration would drop
    it from the live toolset and fail here."""

    async def _run() -> set[str]:
        async with _mcp_session(live_server, mcp_secret) as session:
            result = await session.list_tools()
            return {t.name for t in result.tools}

    assert "detect_levels" in asyncio.run(_run())


def test_detect_chart_patterns_tool_is_registered(live_server: str, mcp_secret: str) -> None:
    """`detect_chart_patterns` (Plan 0052) is wired in `create_mcp_components`
    (needs only the always-present provider + event bus); a forgotten
    registration would drop it from the live toolset and fail here."""

    async def _run() -> set[str]:
        async with _mcp_session(live_server, mcp_secret) as session:
            result = await session.list_tools()
            return {t.name for t in result.tools}

    assert "detect_chart_patterns" in asyncio.run(_run())


# --- exhaustive toolset registration (Plan 0035 phase 7) --------------------------
#
# The safety net the 2026-05-31 audit asked for ("no safety-net test that every
# MCP tool is registered"): build `create_mcp_components` with EVERY dependency
# wired and assert the toolset is exactly the expected set, by name. A forgotten
# `register_*` call fails here; so does a new tool that forgets to update this
# roster (deliberate — the roster is the reviewable record of the agent surface).

EXPECTED_FULL_TOOLSET = {
    "analyze_symbol",
    "annotate_chart",
    "backfill_ohlcv",
    "btc_cycle_snapshot",
    "create_watch",
    "crypto_fear_greed",
    "delete_watch",
    "derivatives_snapshot",
    "detect_chart_patterns",
    "detect_divergences",
    "detect_levels",
    "get_chart_drawings",
    "get_metric_series",
    "get_ohlcv",
    "get_pending_ui_events",
    "list_alerts",
    "list_watches",
    "multi_timeframe_analysis",
    "prediction_market_odds",
    "price_structure",
    "search_prediction_markets",
    "search_symbols",
    "show_chart",
    "update_chart",
    "volume_read",
}


def test_full_toolset_registration_is_exhaustive() -> None:
    # Build `create_mcp_components` with every conditional dependency present
    # (the metric store, the watch repositories) and read the toolset through the
    # low-level server's `tools/list` handler — the same surface the agent sees.
    engine = make_engine(":memory:")
    apply_migrations(engine)
    session_factory = make_session_factory(engine)
    session_manager, _asgi = create_mcp_components(
        provider=_BarsProvider([]),
        event_bus=EventBus(),
        ui_event_buffer=UIEventBuffer(),
        metric_points_repository=MetricPointsRepository(session_factory),
        watches_repository=WatchesRepository(session_factory),
        alerts_repository=AlertsRepository(session_factory),
    )
    handler = session_manager.app.request_handlers[ListToolsRequest]
    result = anyio.run(handler, ListToolsRequest(method="tools/list"))
    tools_result = result.root
    assert isinstance(tools_result, ListToolsResult)
    names = {tool.name for tool in tools_result.tools}
    engine.dispose()

    assert names == EXPECTED_FULL_TOOLSET, (
        f"missing: {sorted(EXPECTED_FULL_TOOLSET - names)}; "
        f"unexpected: {sorted(names - EXPECTED_FULL_TOOLSET)}"
    )
