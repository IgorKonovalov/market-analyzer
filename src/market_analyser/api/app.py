"""FastAPI application factory and bearer-auth middleware.

Two co-tenants share this app and this port:

- The renderer routes (`/healthz`, `/ohlcv`, …) are gated by the per-launch
  `MARKET_ANALYSER_SECRET` env-var bearer (ADR-0011).
- The MCP route prefix (`/mcp`, `/mcp/...`) is gated by a long-lived, on-disk
  bearer loaded from `mcp-secret.json` in the user data directory (ADR-0014).

A single middleware dispatches by route prefix and uses `secrets.compare_digest`
for each comparison. A renderer bearer must never authenticate to `/mcp` and
vice versa — Plan 0006 phase 1's done-when asserts this explicitly.

`GET /healthz` remains auth-exempt so the Electron supervisor can probe
liveness without holding either secret.
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from starlette.routing import Route

from market_analyser import __version__
from market_analyser.alerts.scheduler import WatchScheduler
from market_analyser.api.mcp_app import create_mcp_components
from market_analyser.api.mcp_tools.position_risk import BarsMemo, TierSources
from market_analyser.api.routes.annotations import router as annotations_router
from market_analyser.api.routes.events import router as events_router
from market_analyser.api.routes.ohlcv import router as ohlcv_router
from market_analyser.api.routes.positions import router as positions_router
from market_analyser.api.routes.search import router as search_router
from market_analyser.api.routes.settings import router as settings_router
from market_analyser.api.routes.settings_stop import router as settings_stop_router
from market_analyser.api.routes.ui_events import router as ui_events_router
from market_analyser.api.routes.user_drawings import router as user_drawings_router
from market_analyser.api.routes.watches import router as watches_router
from market_analyser.api.sse_ticket import SseTicketStore
from market_analyser.config import default_app_data_dir
from market_analyser.data.adapters.binance_derivatives import BinanceDerivativesAdapter
from market_analyser.data.adapters.binance_klines import BinanceKlinesAdapter
from market_analyser.data.adapters.binance_leverage_brackets import (
    BinanceLeverageBracketsAdapter,
    Credentials,
)
from market_analyser.data.adapters.bybit_risk_limits import BybitRiskLimitsAdapter
from market_analyser.data.adapters.coinbase import CoinbaseAdapter
from market_analyser.data.adapters.coingecko import CoinGeckoAdapter
from market_analyser.data.adapters.coinmetrics import CoinMetricsCommunityAdapter
from market_analyser.data.adapters.crypto_fear_greed import CryptoFearGreedAdapter
from market_analyser.data.backfill import BackfillCoordinator, SupportsBackfill
from market_analyser.data.default_provider import DefaultMarketDataProvider
from market_analyser.data.metric_accrual import (
    DEFAULT_INTERVAL_SECONDS,
    MetricAccrualJob,
    MetricAccrualSources,
)
from market_analyser.data.provider import MarketDataProvider
from market_analyser.events import EventBus
from market_analyser.persistence.annotations_repository import AnnotationsRepository
from market_analyser.persistence.engine import apply_migrations, make_session_factory
from market_analyser.persistence.repositories.metric_points import MetricPointsRepository
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionsRepository,
)
from market_analyser.persistence.repositories.watches import (
    AlertsRepository,
    WatchesRepository,
)
from market_analyser.persistence.repository import BarRepository
from market_analyser.persistence.secrets import SecretsStore
from market_analyser.ui_events.buffer import UIEventBuffer
from market_analyser.user_drawings import UserDrawingsMirror

AUTH_EXEMPT_PATHS: frozenset[str] = frozenset({"/healthz"})
MCP_PREFIX = "/mcp"
EVENTS_PATH = "/events"


def _binance_read_credentials(
    secrets_store: SecretsStore | None,
) -> Callable[[], Credentials | None]:
    """The Binance read key pair, resolved per call so a key saved in Settings applies
    without a restart; `None` until both halves are set."""

    def resolve() -> Credentials | None:
        if secrets_store is None:
            return None
        key = secrets_store.get("binance_read_api_key")
        secret = secrets_store.get("binance_read_api_secret")
        return (key, secret) if key and secret else None

    return resolve


def create_app(
    *,
    secret: str,
    mcp_secret: str | None = None,
    mcp_secret_path: Path | None = None,
    secrets_store: SecretsStore | None = None,
    provider: MarketDataProvider | None = None,
    annotations_repository: AnnotationsRepository | None = None,
    engine: Engine | None = None,
    dev_origin: str | None = None,
    event_bus: EventBus | None = None,
    sse_ticket_store: SseTicketStore | None = None,
    metric_accrual_enabled: bool = False,
    metric_accrual_interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    metric_accrual_sources: MetricAccrualSources | None = None,
    on_shutdown: Sequence[Callable[[], None]] | None = None,
) -> FastAPI:
    """Build the FastAPI app with the bearer-auth middleware bound to `secret`.

    When `mcp_secret` is provided, the MCP Streamable HTTP sub-app is mounted at
    `/mcp` and gated by that secret. The session manager's `run()` context is
    composed into the FastAPI lifespan; without this the first MCP request
    raises "Task group is not initialized".

    The MCP bearer is stored on `app.state.mcp_secret` (mutable) rather than
    closure-captured by the middleware. Plan 0006 phase 5 needs rotation to
    invalidate active sessions on the next request: the `POST /settings/mcp-
    secret/rotate` route rewrites the file *and* mutates `app.state.mcp_secret`
    in the same handler, so the middleware's next read picks up the new value.

    When `mcp_secret_path` is also provided, the settings routes (GET + POST
    /settings/mcp-secret/...) are registered. Without it, rotation is
    unavailable (no place to write to) and the routes do not exist.

    When `mcp_secret` is `None` (e.g. legacy tests), `/mcp` is unmounted and any
    request to a `/mcp*` path returns 401 (no MCP secret configured), keeping
    the cross-tenant guarantee even when MCP is disabled.

    If `engine` is supplied, Alembic migrations are applied immediately (so a
    broken migration aborts startup, not first-request) and — unless `provider`
    is also supplied — a cache-aware `DefaultMarketDataProvider` is built on top.
    """
    if not secret:
        raise ValueError("create_app requires a non-empty bearer secret")

    metric_points_repository: MetricPointsRepository | None = None
    watches_repository: WatchesRepository | None = None
    alerts_repository: AlertsRepository | None = None
    positions_repository: PositionsRepository | None = None
    account_repository: AccountSettingsRepository | None = None
    if engine is not None:
        apply_migrations(engine)
        session_factory = make_session_factory(engine)
        # The metric store (ADR-0051) backs the historized context series: the F&G /
        # dominance adapters write through into it and the context tools read it.
        metric_points_repository = MetricPointsRepository(session_factory)
        # Watch definitions the lifespan scheduler ticks, and the append-only fire
        # history (ADR-0055).
        watches_repository = WatchesRepository(session_factory)
        alerts_repository = AlertsRepository(session_factory)
        # The owner's positions and the one account's risk budget (Plan 0118).
        positions_repository = PositionsRepository(session_factory)
        account_repository = AccountSettingsRepository(session_factory)
        if provider is None:
            provider = DefaultMarketDataProvider(
                bar_repository=BarRepository(session_factory),
                crypto_fng=CryptoFearGreedAdapter(metric_store=metric_points_repository),
                # Binance then Coinbase (ADR-0052, ADR-0076). Wired only in this
                # composition root: the membership check may lazily fetch the symbol
                # set, so an unwired provider (tests) never reaches the network.
                binance=BinanceKlinesAdapter(
                    symbol_cache_path=default_app_data_dir() / "binance_exchange_info.json",
                ),
                coinbase=CoinbaseAdapter(
                    symbol_cache_path=default_app_data_dir() / "coinbase_products.json",
                ),
            )
        if annotations_repository is None:
            annotations_repository = AnnotationsRepository(session_factory)

    effective_provider = provider if provider is not None else DefaultMarketDataProvider()
    effective_event_bus = event_bus if event_bus is not None else EventBus()
    # The renderer -> agent feedback buffer (ADR-0021); in-memory, ephemeral.
    ui_event_buffer = UIEventBuffer()
    # The read-only shadow of the user's drawings (ADR-0099), shared between the
    # `PUT /user_drawings` route and the `get_chart_drawings` tool.
    user_drawings_mirror = UserDrawingsMirror()
    # The coordinator needs the narrow SupportsBackfill capability; a coverage-less
    # stub provider yields None and the backfill paths refuse with a clear error.
    backfill_coordinator = (
        BackfillCoordinator(provider=effective_provider, event_bus=effective_event_bus)
        if isinstance(effective_provider, SupportsBackfill)
        else None
    )
    # Shared by the `position_risk` tool and the `/positions/{id}/risk` route so both
    # reuse one tier-table cache and one bar-read memo.
    position_tier_sources = TierSources(
        binance=BinanceLeverageBracketsAdapter(_binance_read_credentials(secrets_store)),
        bybit=BybitRiskLimitsAdapter(),
    )
    position_bars_memo = BarsMemo()
    mcp_components = (
        create_mcp_components(
            provider=effective_provider,
            event_bus=effective_event_bus,
            ui_event_buffer=ui_event_buffer,
            user_drawings_mirror=user_drawings_mirror,
            backfill_coordinator=backfill_coordinator,
            metric_points_repository=metric_points_repository,
            watches_repository=watches_repository,
            alerts_repository=alerts_repository,
            positions_repository=positions_repository,
            account_repository=account_repository,
            tier_sources=position_tier_sources,
            position_bars_memo=position_bars_memo,
        )
        if mcp_secret is not None
        else None
    )

    # The watch scheduler (Plan 0060, ADR-0055): the alerting clock, started
    # and stopped with the app lifespan below. Constructed only when the
    # alerting repositories exist (i.e. persistence is wired) — a repo-less
    # test app has no watches to tick and no scheduler either.
    watch_scheduler = (
        WatchScheduler(
            watches_repository=watches_repository,
            alerts_repository=alerts_repository,
            provider=effective_provider,
            event_bus=effective_event_bus,
            ui_event_buffer=ui_event_buffer,
            backfill_coordinator=backfill_coordinator,
            positions_repository=positions_repository,
            metric_points_repository=metric_points_repository,
        )
        if watches_repository is not None and alerts_repository is not None
        else None
    )

    # The metric-accrual job (Plan 0061, ADR-0056): the self-warming clock for
    # the five v2 exogenous series, started and stopped with the app lifespan
    # below. Constructed only when the metric store exists (persistence wired)
    # AND the caller opted in — disabled or persistence-free, no job, and the
    # sources (fakes in tests, real adapters here) are never touched. The
    # product-level on-by-default lives in `AppConfig.metric_accrual_enabled`
    # (__main__ passes it through); this factory's parameter defaults to False
    # because the job ticks immediately at startup — an engine-wired test app
    # that never asked for accrual must never reach the network. All four real
    # adapters construct network-free; only a tick reaches the wire.
    if metric_accrual_enabled and metric_points_repository is not None:
        if metric_accrual_sources is None:
            derivatives_adapter = BinanceDerivativesAdapter(
                metric_store=metric_points_repository,
            )
            metric_accrual_sources = MetricAccrualSources(
                fng=CryptoFearGreedAdapter(metric_store=metric_points_repository),
                macro=CoinGeckoAdapter(metric_store=metric_points_repository),
                funding=derivatives_adapter,
                open_interest=derivatives_adapter,
                mvrv=CoinMetricsCommunityAdapter(metric_store=metric_points_repository),
            )
        metric_accrual_job: MetricAccrualJob | None = MetricAccrualJob(
            metric_store=metric_points_repository,
            sources=metric_accrual_sources,
            interval_seconds=metric_accrual_interval_seconds,
        )
    else:
        metric_accrual_job = None

    @asynccontextmanager
    async def _accrual_running() -> AsyncIterator[None]:
        # The metric-accrual job rides the lifespan exactly like the watch
        # scheduler (ADR-0056 via the ADR-0055 pattern): separate duty,
        # separate clock, same start/cancel discipline.
        if metric_accrual_job is None:
            yield
            return
        task = asyncio.create_task(metric_accrual_job.run())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    @asynccontextmanager
    async def _scheduler_running() -> AsyncIterator[None]:
        # The watch scheduler rides the lifespan (ADR-0055): started once the
        # app is up, cancelled — and awaited — on shutdown so its in-flight
        # tick finishes or unwinds before the process exits.
        if watch_scheduler is None:
            yield
            return
        task = asyncio.create_task(watch_scheduler.run())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # `on_shutdown` callbacks run in a `finally` so process-level cleanup
        # (e.g. lockfile removal from __main__) fires during uvicorn's graceful
        # shutdown — which happens *before* uvicorn re-raises a captured SIGTERM
        # and kills the process. A post-`serve()` `finally` would be unreachable
        # on SIGTERM; this seam is the fix (ADR-0022).
        try:
            if mcp_components is None:
                async with (
                    _scheduler_running(),
                    _accrual_running(),
                ):
                    yield
            else:
                session_manager, _asgi_app = mcp_components
                async with (
                    session_manager.run(),
                    _scheduler_running(),
                    _accrual_running(),
                ):
                    yield
        finally:
            for shutdown_callback in on_shutdown or ():
                shutdown_callback()

    app = FastAPI(title="market-analyser", version=__version__, lifespan=lifespan)
    app.state.provider = effective_provider
    app.state.annotations_repository = annotations_repository
    # The metric-points store (Plan 0055, ADR-0051) — None without an engine;
    # the MCP metric-series tools receive it directly via create_mcp_components.
    app.state.metric_points_repository = metric_points_repository
    app.state.mcp_secret = mcp_secret
    app.state.mcp_secret_path = mcp_secret_path
    # The third-party API-key store (Plan 0032, ADR-0038) backs the renderer-only
    # write/status secret endpoints and is read server-side by DeFi adapters.
    # Tests pass a tmp-path store; production wires `<data-dir>/secrets.json`.
    app.state.secrets_store = secrets_store
    # The event bus is the seam between MCP `show_*` tools (phase 3 publishers)
    # and the renderer's `useEventStream` (phase 4 consumer). One per app
    # instance — fresh per test, persistent in production.
    app.state.event_bus = effective_event_bus
    # The SSE ticket store (Plan 0072 phase 4, ADR-0066): mints/consumes the
    # short-lived single-use tickets that authenticate `GET /events` so the
    # durable bearer never rides the stream URL. One per app instance; always
    # present (the middleware and mint route both read it from app.state).
    app.state.sse_ticket_store = (
        sse_ticket_store if sse_ticket_store is not None else SseTicketStore()
    )
    # Plan 0014: the buffer is the renderer→agent seam (POST /ui_events appends;
    # the phase-2 MCP tool/resource read it). Ungated per ADR-0101.
    app.state.ui_event_buffer = ui_event_buffer
    # Plan 0104 (ADR-0099): the user-drawings mirror — the same instance the
    # `PUT /user_drawings` route writes and the `get_chart_drawings` MCP tool reads.
    app.state.user_drawings_mirror = user_drawings_mirror
    # The backfill coordinator (Plan 0013) is exposed on app.state so a future
    # phase / route can introspect in-flight backfills; the MCP tools receive it
    # directly via create_mcp_components.
    app.state.backfill_coordinator = backfill_coordinator
    # The watch scheduler (Plan 0060) — None without persistence. /healthz
    # reads its heartbeat; the alerting MCP tools only touch the repositories.
    app.state.watch_scheduler = watch_scheduler
    # The metric-accrual job (Plan 0061, ADR-0056) — None when disabled or
    # persistence-free. /healthz reads its heartbeat; tests drive tick_once.
    app.state.metric_accrual_job = metric_accrual_job
    # The alerting repositories (Plan 0060 phase 4): consumed by the renderer
    # routes below (watch list, enable/disable, alert history).
    app.state.watches_repository = watches_repository
    app.state.alerts_repository = alerts_repository
    app.state.positions_repository = positions_repository
    app.state.account_repository = account_repository
    app.state.position_tier_sources = position_tier_sources
    app.state.position_bars_memo = position_bars_memo

    @app.middleware("http")
    async def bearer_auth(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        if path in AUTH_EXEMPT_PATHS:
            return await call_next(request)
        # The SSE stream authenticates with a short-lived, single-use ticket in
        # the query string (ADR-0066), never the durable bearer: browser
        # `EventSource` can't set headers, and a leaked ticket is worthless in
        # seconds. The ticket is minted by the bearer-gated `POST /events/ticket`
        # and consumed here (single use — one stream per ticket). Every other
        # route, the mint endpoint included, takes the header-bearer path below.
        if path == EVENTS_PATH:
            ticket = request.query_params.get("ticket", "")
            ticket_store: SseTicketStore | None = request.app.state.sse_ticket_store
            if not ticket or ticket_store is None or not ticket_store.consume(ticket):
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
            return await call_next(request)
        # Resolve the bearer token from the Authorization header — the only auth
        # path for every renderer/MCP route now that `/events` uses tickets.
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer":
            token = ""
        if not token:
            return JSONResponse({"detail": "unauthorized"}, status_code=401)
        is_mcp = path == MCP_PREFIX or path.startswith(MCP_PREFIX + "/")
        if is_mcp:
            # Read fresh from app.state every request — rotation mutates this in
            # place and the next request must see the new secret. Closure-
            # capturing `mcp_secret` here would break the rotate-invalidates
            # contract from phase 5's done-when.
            current_mcp_secret = request.app.state.mcp_secret
            if current_mcp_secret is None or not secrets.compare_digest(token, current_mcp_secret):
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
        else:
            if not secrets.compare_digest(token, secret):
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
        return await call_next(request)

    # CORS for Electron's Vite dev origin (e.g. http://localhost:5173). Added
    # AFTER the bearer middleware so Starlette wraps it OUTERMOST and the
    # browser's OPTIONS preflight is short-circuited before bearer 401s it.
    # Loopback-only by the `__main__` validator; unset in packaged builds so
    # this branch never installs in production.
    if dev_origin is not None:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[dev_origin],
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
            max_age=600,
        )

    @app.get("/healthz")
    def healthz(authorization: str | None = Header(default=None)) -> dict[str, object]:
        # Auth-exempt for the unauthenticated liveness probe (spawn-path
        # `waitForHealthz`), but ADR-0020 has the route disclose the resolved
        # `data_dir` to callers who present the renderer bearer so the
        # Electron attach path can confirm sidecar identity. MCP bearer holders
        # are not authorised — `data_dir` is renderer-only.
        body: dict[str, object] = {"ok": True, "version": __version__}
        if watch_scheduler is not None:
            # The alerting heartbeat (Plan 0060, ADR-0055): a wedged scheduler
            # must degrade loudly, and this is the existing health surface.
            # Liveness + error metadata only — no watch definitions, no alert
            # payloads, no secrets (error strings name exception types and
            # watch ids, nothing credential-shaped).
            body["alert_scheduler"] = watch_scheduler.heartbeat().model_dump(mode="json")
        if metric_accrual_job is not None:
            # The self-warming heartbeat (Plan 0061, ADR-0056): per-series
            # freshness must be observable, not discoverable-by-forensics.
            # Liveness + per-series status only — no metric values, no secrets.
            body["metric_accrual"] = metric_accrual_job.heartbeat().model_dump(mode="json")
        if authorization:
            scheme, _, token = authorization.partition(" ")
            if scheme.lower() == "bearer" and token and secrets.compare_digest(token, secret):
                body["data_dir"] = str(default_app_data_dir())
        return body

    app.include_router(ohlcv_router)
    app.include_router(search_router)

    if annotations_repository is not None:
        app.include_router(annotations_router)

    # The settings router carries both the MCP-secret routes (need a secret path)
    # and the third-party API-key routes (need a secrets store). Register it when
    # *either* backing resource is present; each route 503s defensively if its own
    # resource is absent.
    if (mcp_secret is not None and mcp_secret_path is not None) or secrets_store is not None:
        app.include_router(settings_router)

    # The Alerts surface routes (Plan 0060 phase 4): watch list +
    # enable/disable + alert history. Renderer-bearer-gated by the central
    # middleware; mounted only when the alerting repositories exist.
    if watches_repository is not None and alerts_repository is not None:
        app.include_router(watches_router)

    if positions_repository is not None:
        app.include_router(positions_router)

    # `POST /settings/stop` is always registered (no MCP-secret dependency).
    # Renderer-bearer-gated by the central middleware; an agent on `/mcp`
    # cannot stop the sidecar through this route.
    app.include_router(settings_stop_router)

    # `GET /events` SSE stream + `POST /events/ticket` mint. The stream is
    # authenticated by a short-lived single-use ticket in `?ticket=` (ADR-0066),
    # never the durable bearer; the mint endpoint is renderer-bearer-gated by the
    # central middleware, `/events` by the ticket check in that middleware.
    app.include_router(events_router)

    # Plan 0014: UI-event ingress (POST /ui_events). Renderer-bearer-gated by
    # the central middleware; no MCP-secret dependency, so always registered.
    # Forwarding is unconditional per ADR-0101 — no agent-mode routes.
    app.include_router(ui_events_router)

    # Plan 0104 (ADR-0099): user-drawing read-back ingress (PUT /user_drawings/
    # {symbol}). Renderer-bearer-gated by the central middleware; no MCP-secret
    # dependency, so always registered. The agent reads the mirror back through
    # the `get_chart_drawings` MCP tool.
    app.include_router(user_drawings_router)

    if mcp_components is not None:
        _, asgi_app = mcp_components
        # Use Route, not Mount: Mount("/mcp", sub_app) issues a 307 redirect
        # from /mcp → /mcp/ which trips simple MCP clients on POST. Route
        # binds exactly to `/mcp` with no path-suffix semantics.
        app.routes.append(
            Route(MCP_PREFIX, endpoint=asgi_app, methods=["GET", "POST", "DELETE"]),
        )

    return app
