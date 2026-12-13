"""FastMCP server assembly (ADR-0014, Plan 0006 phase 4; consolidated Plan 0017).

`create_mcp_components` is a thin hub: it constructs the `FastMCP` server, calls
one `register_<tool>(server, *, deps)` per tool (each tool lives in its own
`mcp_tools/<tool>.py` module), and wires the Streamable-HTTP transport. It holds
no tool or resource definitions itself — to find a tool, open its module; to add
one, add a module and one `register_*` call here.

Dependencies (provider, repositories, event bus, UI-event buffer) are injected as
keyword arguments and threaded to the relevant `register_*` calls. Tests inject
fakes; production passes the live provider and repos built from the SQLite engine.

The MCP transport is Streamable HTTP at exactly `/mcp` (no trailing-slash
redirect). We deliberately bypass `FastMCP.streamable_http_app()`'s outer
Starlette wrapper because mounting that on FastAPI under `/mcp` issues a 307
redirect from `/mcp` → `/mcp/` (Starlette's Mount semantics for empty-suffix
paths), which trips simple MCP clients that don't follow redirects for POST.
Instead we surface the inner `StreamableHTTPASGIApp` and register it as a single
ASGI route on the FastAPI app.

`stateless_http=True` + `json_response=True` keep the transport simple: no event
store, no SSE long-poll for now, every request gets a fully-buffered JSON
response.
"""

from __future__ import annotations

from collections.abc import Mapping

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import StreamableHTTPASGIApp
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from market_analyser.api.mcp_tools.analyze_symbol import register_analyze_symbol
from market_analyser.api.mcp_tools.annotate_chart import register_annotate_chart
from market_analyser.api.mcp_tools.backfill_ohlcv import register_backfill_ohlcv
from market_analyser.api.mcp_tools.crypto_fear_greed import register_crypto_fear_greed
from market_analyser.api.mcp_tools.cycle_snapshot import register_btc_cycle_snapshot
from market_analyser.api.mcp_tools.derivatives_snapshot import (
    DerivativesSource,
    register_derivatives_snapshot,
)
from market_analyser.api.mcp_tools.detect_chart_patterns import register_detect_chart_patterns
from market_analyser.api.mcp_tools.detect_divergences import register_detect_divergences
from market_analyser.api.mcp_tools.detect_levels import register_detect_levels
from market_analyser.api.mcp_tools.get_chart_drawings import register_get_chart_drawings
from market_analyser.api.mcp_tools.get_ohlcv import register_get_ohlcv
from market_analyser.api.mcp_tools.get_pending_ui_events import register_get_pending_ui_events
from market_analyser.api.mcp_tools.metric_series import register_get_metric_series
from market_analyser.api.mcp_tools.multi_timeframe_analysis import (
    register_multi_timeframe_analysis,
)
from market_analyser.api.mcp_tools.position_risk import (
    BarsMemo,
    TierSources,
    register_position_risk,
)
from market_analyser.api.mcp_tools.positions import register_positions
from market_analyser.api.mcp_tools.prediction_markets import register_prediction_market_tools
from market_analyser.api.mcp_tools.price_structure import register_price_structure
from market_analyser.api.mcp_tools.search_symbols import register_search_symbols
from market_analyser.api.mcp_tools.show_chart import register_show_chart
from market_analyser.api.mcp_tools.update_chart import register_update_chart
from market_analyser.api.mcp_tools.volume_read import register_volume_read
from market_analyser.api.mcp_tools.watches import register_watch_tools
from market_analyser.data.adapters.binance_derivatives import BinanceDerivativesAdapter
from market_analyser.data.adapters.bybit_risk_limits import BybitRiskLimitsAdapter
from market_analyser.data.adapters.coinmetrics import CoinMetricsCommunityAdapter
from market_analyser.data.adapters.polymarket import PolymarketOddsAdapter
from market_analyser.data.backfill import BackfillCoordinator
from market_analyser.data.provider import MarketDataProvider
from market_analyser.data.sources import MetricSeriesSource, PredictionMarketSource
from market_analyser.events import EventBus
from market_analyser.persistence.repositories.metric_points import MetricPointsRepository
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionsRepository,
)
from market_analyser.persistence.repositories.watches import (
    AlertsRepository,
    WatchesRepository,
)
from market_analyser.ui_events.buffer import UIEventBuffer
from market_analyser.user_drawings import UserDrawingsMirror


def create_mcp_components(
    *,
    provider: MarketDataProvider,
    event_bus: EventBus,
    ui_event_buffer: UIEventBuffer,
    user_drawings_mirror: UserDrawingsMirror | None = None,
    backfill_coordinator: BackfillCoordinator | None = None,
    metric_points_repository: MetricPointsRepository | None = None,
    derivatives_source: DerivativesSource | None = None,
    mvrv_source: MetricSeriesSource | None = None,
    watches_repository: WatchesRepository | None = None,
    alerts_repository: AlertsRepository | None = None,
    prediction_market_sources: Mapping[str, PredictionMarketSource] | None = None,
    positions_repository: PositionsRepository | None = None,
    account_repository: AccountSettingsRepository | None = None,
    tier_sources: TierSources | None = None,
    position_bars_memo: BarsMemo | None = None,
) -> tuple[StreamableHTTPSessionManager, StreamableHTTPASGIApp]:
    """Build the FastMCP server and return its session manager + ASGI handler.

    Returns `(session_manager, asgi_app)`. The caller must:
    - run `session_manager.run()` as part of the FastAPI lifespan (without this,
      the first request raises "Task group is not initialized"); and
    - mount `asgi_app` at `/mcp` as a single ASGI route (not a Mount, to avoid
      the trailing-slash redirect).

    Tools that need persistence (the metric store, the watch repositories) are
    registered only when it is wired; a persistence-free caller gets the smaller
    toolset rather than tools that fail on every call.
    """
    server = FastMCP(
        name="market-analyser",
        stateless_http=True,
        json_response=True,
    )

    # `backfill_coordinator` is None for coverage-less stub providers; the backfill
    # paths then refuse with a clear error and get_ohlcv falls back to a plain fetch.
    register_get_ohlcv(server, provider=provider, backfill_coordinator=backfill_coordinator)
    register_backfill_ohlcv(server, backfill_coordinator=backfill_coordinator)
    register_search_symbols(server, provider=provider)

    # Viewer control: chart display, the agent's drawing set, the user's drawings.
    register_show_chart(server, event_bus=event_bus)
    register_update_chart(server, event_bus=event_bus)
    register_annotate_chart(server, event_bus=event_bus)
    register_get_chart_drawings(
        server,
        user_drawings_mirror=(
            user_drawings_mirror if user_drawings_mirror is not None else UserDrawingsMirror()
        ),
    )
    register_get_pending_ui_events(server, ui_event_buffer=ui_event_buffer)

    # Deterministic chart reads over cached bars; conditions only.
    register_analyze_symbol(server, provider=provider)
    register_multi_timeframe_analysis(server, provider=provider)
    register_detect_levels(server, provider=provider, event_bus=event_bus)
    register_detect_chart_patterns(server, provider=provider, event_bus=event_bus)
    register_detect_divergences(server, provider=provider, event_bus=event_bus)
    register_price_structure(server, provider=provider)
    register_volume_read(server, provider=provider)
    register_crypto_fear_greed(server, provider=provider)

    # Polymarket odds (ADR-0041): keyless public reads; construction is network-free.
    register_prediction_market_tools(
        server,
        prediction_market_sources=(
            prediction_market_sources
            if prediction_market_sources is not None
            else {"polymarket": PolymarketOddsAdapter()}
        ),
    )

    if metric_points_repository is not None:
        # Context reads come from the metric store offline; only `refresh=true` touches
        # the network, so the real adapters are safe defaults when none is injected.
        register_btc_cycle_snapshot(
            server,
            provider=provider,
            metric_points_repository=metric_points_repository,
            mvrv_source=(
                mvrv_source
                if mvrv_source is not None
                else CoinMetricsCommunityAdapter(metric_store=metric_points_repository)
            ),
        )
        register_get_metric_series(server, metric_points_repository=metric_points_repository)
        register_derivatives_snapshot(
            server,
            metric_points_repository=metric_points_repository,
            derivatives_source=(
                derivatives_source
                if derivatives_source is not None
                else BinanceDerivativesAdapter(metric_store=metric_points_repository)
            ),
        )

    # The scheduler that evaluates watches lives in the app lifespan; these tools
    # only manage definitions and read history.
    if watches_repository is not None and alerts_repository is not None:
        register_watch_tools(
            server,
            watches_repository=watches_repository,
            alerts_repository=alerts_repository,
        )

    if positions_repository is not None and account_repository is not None:
        register_positions(
            server,
            positions_repository=positions_repository,
            account_repository=account_repository,
        )
        # Tier tables are fetched on call only. The default carries Bybit's public
        # endpoint and no Binance adapter (no key), so liquidation falls back to the
        # bundled `estimate` table there.
        register_position_risk(
            server,
            provider=provider,
            event_bus=event_bus,
            positions_repository=positions_repository,
            account_repository=account_repository,
            metric_points_repository=metric_points_repository,
            tier_sources=(
                tier_sources
                if tier_sources is not None
                else TierSources(bybit=BybitRiskLimitsAdapter())
            ),
            bars_memo=position_bars_memo,
        )

    # streamable_http_app() also lazily constructs the session manager; we call
    # it for that side effect even though we discard the returned Starlette app.
    server.streamable_http_app()
    session_manager = server.session_manager
    asgi_app = StreamableHTTPASGIApp(session_manager)
    return session_manager, asgi_app
