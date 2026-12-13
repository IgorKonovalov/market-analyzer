"""Golden-path smoke driver (Plan 0016).

A runnable module — *not* pytest-collected (no `test_` prefix) — that attaches
to a live `pnpm dev:all` sidecar and drives one end-to-end golden path through
every shipped layer against **live** upstreams (Binance, Alternative.me):

     1. attach + /healthz identity      4. crypto_fear_greed (live Alternative.me)
     2. get_ohlcv 1d + 4h (live Binance) 5. search_symbols (live exchange sets)
     3. show_chart -> viewer            6. SSE liveness (chart.show observed
                                           end-to-end)

(Plan 0118 removed the backtest, screener, news, StockTwits, annotation-write
and CLI steps along with the surfaces they drove.)

It prints one `PASS`/`FAIL`/`UPSTREAM-DOWN` line per step and exits non-zero iff
any step is `FAIL`. A step that fails only because the upstream is unavailable
(typed `ResilientHttpError` from the sidecar, or a 5xx) is reported
`UPSTREAM-DOWN` and is non-fatal — the operator can tell "their problem" from
"our problem" at a glance.

All network I/O lives inside `main()` (and the step bodies it calls); importing
this module touches no network. REST routes are driven with stdlib `urllib`
(matching `api/__main__.py`'s `stop` path); MCP tools are driven with the `mcp`
package's Streamable-HTTP client — exported as `streamable_http_client` in the
pinned `mcp==1.27.1` (the plan's guessed `streamablehttp_client` spelling does
not exist in this version; no raw-JSON-RPC fallback was needed).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from market_analyser.api.lockfile import DEFAULT_LOCKFILE_NAME, read_lockfile
from market_analyser.api.mcp_secret import read_secret_record
from market_analyser.config import default_app_data_dir
from market_analyser.data._http import ResilientHttpError

# Mirrors `api/__main__.MCP_SECRET_FILENAME` without importing that
# uvicorn-heavy module just for a constant.
MCP_SECRET_FILENAME = "mcp-secret.json"

# Golden-path fixtures, named in one place for an easy swap (plan assumption 3).
# The window is fully in the past so the cached bars are stable.
SYMBOL = "BTCUSDT"
TIMEFRAME = "1d"
WINDOW_START = datetime(2026, 1, 1, tzinfo=UTC)
WINDOW_END = datetime(2026, 3, 1, tzinfo=UTC)

REST_TIMEOUT_S = 30.0
MCP_TIMEOUT_S = 60.0
SSE_LIVENESS_TIMEOUT_S = 20.0

# The visual half — the script drives the SSE-publishing tools so these land in
# the live viewer, but only a human can confirm they rendered. Kept in sync with
# the "Smoke check" section of docs/onboarding/claude-code-setup.md.
MANUAL_CHECKLIST = """\
Manual visual checklist - watch the live viewer (the script cannot assert these):
  [ ] 1. BTCUSDT daily candles render in the viewer after step 3 (show_chart)."""


# --------------------------------------------------------------------------- #
# Pure, network-free helpers (unit-tested in test_golden_path_helpers.py)
# --------------------------------------------------------------------------- #


class Status(StrEnum):
    """The three outcomes a step can report."""

    PASS = "PASS"
    FAIL = "FAIL"
    UPSTREAM_DOWN = "UPSTREAM-DOWN"


@dataclass(frozen=True)
class StepResult:
    name: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class Connection:
    """Everything needed to drive the live sidecar, read from disk on attach."""

    port: int
    renderer_bearer: str
    mcp_bearer: str
    data_dir: Path

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class SidecarNotRunning(Exception):
    """No live sidecar discoverable from the data dir — the operator must start one."""


class UpstreamUnavailable(Exception):
    """A live upstream (Binance/Alternative.me) is down — distinct from an integration break."""


def read_connection(data_dir: Path) -> Connection:
    """Read the live sidecar's port + bearers from `<data_dir>/sidecar.lock`
    and `<data_dir>/mcp-secret.json`.

    Raises `SidecarNotRunning` (naming `pnpm dev:all`) when either file is
    absent — the hybrid flow needs the viewer up for the visual half.
    """
    lock_path = data_dir / DEFAULT_LOCKFILE_NAME
    record = read_lockfile(lock_path)
    if record is None:
        raise SidecarNotRunning(
            f"no sidecar lockfile at {lock_path}. Run `pnpm dev:all` first.",
        )
    secret_path = data_dir / MCP_SECRET_FILENAME
    if not secret_path.exists():
        raise SidecarNotRunning(
            f"no MCP secret at {secret_path}. Run `pnpm dev:all` first.",
        )
    mcp_bearer = read_secret_record(secret_path).secret
    return Connection(
        port=record.port,
        renderer_bearer=record.renderer_secret,
        mcp_bearer=mcp_bearer,
        data_dir=data_dir,
    )


def classify_error(exc: BaseException) -> Status:
    """Map an exception to a step status.

    An assertion mismatch is *our* integration breaking (`FAIL`). A typed
    `ResilientHttpError`/`UpstreamUnavailable`, or a 5xx HTTP response, is the
    upstream being unavailable (`UPSTREAM-DOWN`). Anything else defaults to
    `FAIL` — an unexpected error is our problem until proven otherwise.
    """
    if isinstance(exc, AssertionError):
        return Status.FAIL
    if isinstance(exc, (ResilientHttpError, UpstreamUnavailable)):
        return Status.UPSTREAM_DOWN
    if isinstance(exc, urllib.error.HTTPError) and exc.code >= 500:
        return Status.UPSTREAM_DOWN
    return Status.FAIL


def exit_code(results: Sequence[StepResult]) -> int:
    """Process exit code: 1 iff any step is `FAIL`. An `UPSTREAM-DOWN`-only run
    exits 0 (with the warning visible in the report)."""
    return 1 if any(r.status is Status.FAIL for r in results) else 0


def format_report(results: Sequence[StepResult]) -> str:
    """Render the one-line-per-step report plus a one-line tally."""
    lines = [
        f"[{r.status.value:>13}] {r.name}" + (f" - {r.detail}" if r.detail else "") for r in results
    ]
    n_pass = sum(1 for r in results if r.status is Status.PASS)
    n_fail = sum(1 for r in results if r.status is Status.FAIL)
    n_down = sum(1 for r in results if r.status is Status.UPSTREAM_DOWN)
    lines.append("")
    lines.append(f"{n_pass} PASS, {n_fail} FAIL, {n_down} UPSTREAM-DOWN")
    return "\n".join(lines)


# The upstream-failure `partial_reason` values get reported by get_ohlcv as data
# (Plan 0013), not as a raised exception, so a live upstream hiccup during the smoke
# run must be mapped back to the UPSTREAM-DOWN bucket explicitly.
_OHLCV_UPSTREAM_REASONS = frozenset({"rate_limited", "upstream_unavailable", "unknown_symbol"})


def unwrap_ohlcv_bars(payload: dict[str, Any]) -> list[Any]:
    """Unwrap a `get_ohlcv` MCP response (`GetOhlcvResponse`, Plan 0013 phase 2)
    into its `bars` list, translating a partial result into the right step outcome.

    The tool returns `{bars, partial_reason, message}` (no longer a bare list).
    `partial_reason` is `None` on a clean read; one of `rate_limited`/
    `upstream_unavailable`/`unknown_symbol` when only some gaps could be filled —
    an upstream failure surfaced as data rather than an exception; or
    `backfill_async_pending` only when `backfill_async=true` was requested. The
    smoke driver calls get_ohlcv synchronously (`backfill_async=false`), so:

    - a clean response (`partial_reason is None`) yields the bars;
    - an upstream `partial_reason` raises `UpstreamUnavailable`, so the classifier
      reports the step `UPSTREAM-DOWN` (their problem) rather than `FAIL`;
    - any other shape (missing `bars`, `backfill_async_pending`, an unknown
      reason) is our integration breaking -> `AssertionError` (`FAIL`).
    """
    bars = payload.get("bars")
    assert isinstance(bars, list), f"get_ohlcv response has no 'bars' list: {sorted(payload)}"
    reason = payload.get("partial_reason")
    if reason in _OHLCV_UPSTREAM_REASONS:
        raise UpstreamUnavailable(f"get_ohlcv partial ({reason}): {payload.get('message')}")
    assert reason is None, (
        f"unexpected get_ohlcv partial_reason {reason!r}: {payload.get('message')}"
    )
    return bars


# --------------------------------------------------------------------------- #
# Network plumbing (only ever called from main())
# --------------------------------------------------------------------------- #


def _rest(
    conn: Connection,
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    bearer: str | None = None,
) -> tuple[int, Any]:
    """Issue a REST request via stdlib urllib. Lets `HTTPError` propagate so the
    classifier can distinguish a 5xx (UPSTREAM-DOWN) from a 4xx (FAIL)."""
    url = f"{conn.base_url}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(  # loopback-only, scheme is our own
        url,
        method=method,
        headers={"Authorization": f"Bearer {bearer or conn.renderer_bearer}"},
    )
    with urllib.request.urlopen(req, timeout=REST_TIMEOUT_S) as resp:
        body = resp.read()
        parsed = json.loads(body) if body else None
        return resp.status, parsed


@asynccontextmanager
async def mcp_session(conn: Connection) -> AsyncIterator[ClientSession]:
    """Open an initialized MCP client session against `/mcp` with the MCP bearer."""
    async with (
        httpx.AsyncClient(
            headers={"Authorization": f"Bearer {conn.mcp_bearer}"},
            timeout=httpx.Timeout(MCP_TIMEOUT_S),
        ) as http_client,
        streamable_http_client(
            f"{conn.base_url}/mcp",
            http_client=http_client,
        ) as (read_stream, write_stream, _get_session_id),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        yield session


def _content_text(content: Sequence[Any]) -> str:
    return " ".join(getattr(block, "text", "") for block in content).strip()


_UPSTREAM_HINTS = ("request failed after", "ResilientHttpError", "timed out", "502", "503", "504")


async def _call_tool(session: ClientSession, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Call an MCP tool, raising `UpstreamUnavailable` when the error reads like an
    upstream failure and `AssertionError` otherwise. Returns the structured dict."""
    result = await session.call_tool(name, args)
    if result.isError:
        message = _content_text(result.content)
        if any(hint in message for hint in _UPSTREAM_HINTS):
            raise UpstreamUnavailable(f"{name}: {message}")
        raise AssertionError(f"{name} errored: {message}")
    assert result.structuredContent is not None, f"{name}: no structured content"
    return dict(result.structuredContent)


class SseReader:
    """Background thread subscribing to `GET /events` and collecting envelope types.

    `connected` is set once the first SSE line arrives (the `retry:` preamble),
    which guarantees the server-side subscription is active — so the caller can
    wait for it before publishing the events it expects to observe.
    """

    def __init__(self, conn: Connection) -> None:
        # ADR-0066: the stream authenticates with a short-lived ticket minted
        # from the bearer, never the bearer in the URL. Mint happens in `_run`.
        self._base_url = conn.base_url
        self._bearer = conn.renderer_bearer
        self.types: set[str] = set()
        self.connected = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def wait_connected(self, timeout: float) -> bool:
        return self.connected.wait(timeout)

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            mint_req = urllib.request.Request(
                f"{self._base_url}/events/ticket",
                method="POST",
                headers={"Authorization": f"Bearer {self._bearer}"},
            )
            with urllib.request.urlopen(mint_req, timeout=REST_TIMEOUT_S) as mr:
                ticket = json.loads(mr.read().decode("utf-8"))["ticket"]
            url = f"{self._base_url}/events?ticket={urllib.parse.quote(ticket)}"
            req = urllib.request.Request(url)  # loopback only
            with urllib.request.urlopen(req, timeout=REST_TIMEOUT_S) as resp:
                for raw in resp:
                    self.connected.set()
                    if self._stop.is_set():
                        return
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        envelope = json.loads(line[len("data:") :].strip())
                    except json.JSONDecodeError:
                        continue
                    event_type = envelope.get("type")
                    if isinstance(event_type, str):
                        self.types.add(event_type)
        except Exception:  # a dead reader just yields no frames
            self.connected.set()


# --------------------------------------------------------------------------- #
# Golden-path steps (each takes its clients as args — no module-level state)
# --------------------------------------------------------------------------- #


def step_health(conn: Connection) -> str:
    status, body = _rest(conn, "GET", "/healthz")
    assert status == 200, f"/healthz returned {status}"
    assert body.get("ok") is True, f"/healthz ok != True: {body}"
    reported = body.get("data_dir")
    assert reported == str(conn.data_dir), (
        f"data_dir mismatch: /healthz={reported!r}, lockfile-dir={str(conn.data_dir)!r}"
    )
    return f"data_dir={reported}"


async def step_ohlcv(session: ClientSession) -> str:
    payload = await _call_tool(
        session,
        "get_ohlcv",
        {
            "symbol": SYMBOL,
            "timeframe": TIMEFRAME,
            "start": WINDOW_START.isoformat(),
            "end": WINDOW_END.isoformat(),
        },
    )
    bars = unwrap_ohlcv_bars(payload)
    assert len(bars) >= 1, "get_ohlcv returned zero bars"
    for bar in bars:
        for key in ("open", "high", "low", "close"):
            value = bar[key]
            assert isinstance(value, (int, float)) and math.isfinite(value) and value > 0, (
                f"bar {key}={value!r} is not a finite positive float"
            )
        assert bar["volume"] >= 0, f"bar volume {bar['volume']!r} < 0"
        event_ts = datetime.fromisoformat(bar["event_ts"])
        assert WINDOW_START <= event_ts <= WINDOW_END, f"bar event_ts {event_ts} outside window"
    return f"{len(bars)} bars in window"


async def step_ohlcv_4h(session: ClientSession) -> str:
    # Opportunistic liveness for a Plan 0025 timeframe: 4h is native on Binance
    # (ADR-0052) and its history is uncapped, so the same stable past window is
    # valid; assert the bars come back stamped 4h and aligned to the fixed UTC
    # grid (00/04/08/12/16/20).
    payload = await _call_tool(
        session,
        "get_ohlcv",
        {
            "symbol": SYMBOL,
            "timeframe": "4h",
            "start": WINDOW_START.isoformat(),
            "end": WINDOW_END.isoformat(),
        },
    )
    bars = unwrap_ohlcv_bars(payload)
    assert len(bars) >= 1, "get_ohlcv(4h) returned zero bars"
    for bar in bars:
        assert bar["timeframe"] == "4h", f"bar timeframe {bar['timeframe']!r} != 4h"
        event_ts = datetime.fromisoformat(bar["event_ts"])
        assert event_ts.hour % 4 == 0 and event_ts.minute == 0, (
            f"4h bar {event_ts.isoformat()} not on the 00/04/08/12/16/20 UTC grid"
        )
    return f"{len(bars)} 4h bars on the UTC grid"


async def step_show_chart(session: ClientSession) -> str:
    payload = await _call_tool(
        session,
        "show_chart",
        {
            "symbol": SYMBOL,
            "timeframe": TIMEFRAME,
            "range_start": WINDOW_START.isoformat(),
            "range_end": WINDOW_END.isoformat(),
        },
    )
    assert payload.get("event_published") is True, payload
    assert payload.get("type") == "chart.show", payload
    return "chart.show published"


async def step_fear_greed(session: ClientSession) -> str:
    # crypto_fear_greed takes a single empty Pydantic-model param, so its MCP
    # arguments nest under `params` with no fields. The index is market-wide and
    # updates ~daily, so the only stable assertions are the response shape plus
    # the value/label invariants.
    payload = await _call_tool(session, "crypto_fear_greed", {"params": {}})
    assert set(payload) == {"value", "classification", "published_at", "queried_at", "source"}, (
        f"crypto_fear_greed shape unexpected: {sorted(payload)}"
    )
    value = payload["value"]
    assert isinstance(value, int) and 0 <= value <= 100, f"F&G value out of range: {value!r}"
    assert payload["classification"] in (
        "Extreme Fear",
        "Fear",
        "Neutral",
        "Greed",
        "Extreme Greed",
    ), f"unknown F&G classification: {payload['classification']!r}"
    assert payload.get("published_at"), "crypto_fear_greed missing published_at"
    assert payload.get("queried_at"), "crypto_fear_greed missing queried_at"
    assert payload["source"] == "alternative.me-fng", payload
    return f"value={value} ({payload['classification']})"


async def step_search(session: ClientSession) -> str:
    # search_symbols resolves a query to fetchable exchange symbols (Plan 0024 /
    # ADR-0026, Binance then Coinbase since Plan 0118) — the agent's recovery path
    # for get_ohlcv's unknown_symbol. The exchange search matches symbol strings,
    # so query "BTC" and assert at least one BTC* hit; every returned `symbol` is
    # in the OHLCV namespace by construction, so the response shape + a BTC hit
    # are the stable asserts. A single Pydantic-model param, so the arguments
    # nest under `params`.
    payload = await _call_tool(session, "search_symbols", {"params": {"query": "BTC"}})
    results = payload["results"]
    assert isinstance(results, list), f"results is not a list: {type(results).__name__}"
    assert results, "search_symbols('BTC') returned zero matches"
    for row in results:
        assert row.get("symbol"), f"search result missing symbol: {row}"
        assert {"name", "exchange", "quote_type"} <= set(row), (
            f"search result missing a SymbolInfo field: {sorted(row)}"
        )
    assert any("BTC" in row["symbol"].upper() for row in results), (
        f"no BTC* symbol in search results: {[r['symbol'] for r in results]}"
    )
    assert payload.get("queried_at"), "search_symbols reply missing queried_at"
    return f"{len(results)} matches; symbols={[r['symbol'] for r in results][:3]}"


def step_sse_liveness(reader: SseReader) -> str:
    expected = {"chart.show"}
    deadline = time.monotonic() + SSE_LIVENESS_TIMEOUT_S
    while time.monotonic() < deadline and not expected <= reader.types:
        time.sleep(0.1)
    missing = expected - reader.types
    assert not missing, f"SSE did not deliver {sorted(missing)} (saw {sorted(reader.types)})"
    return f"observed {sorted(expected)}"


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #


@dataclass
class _Results:
    items: list[StepResult] = field(default_factory=list)

    def run_sync(self, name: str, fn: Callable[[], str]) -> None:
        self.items.append(_capture(name, fn))

    async def run_async(self, name: str, coro: Awaitable[str]) -> None:
        self.items.append(await _capture_async(name, coro))


def _capture(name: str, fn: Callable[[], str]) -> StepResult:
    try:
        return StepResult(name=name, status=Status.PASS, detail=fn())
    except Exception as exc:  # classifier decides FAIL vs UPSTREAM-DOWN
        return StepResult(name=name, status=classify_error(exc), detail=_describe(exc))


async def _capture_async(name: str, coro: Awaitable[str]) -> StepResult:
    try:
        return StepResult(name=name, status=Status.PASS, detail=await coro)
    except Exception as exc:
        return StepResult(name=name, status=classify_error(exc), detail=_describe(exc))


def _describe(exc: BaseException) -> str:
    return str(exc) or type(exc).__name__


async def _amain() -> int:
    data_dir = default_app_data_dir()
    try:
        conn = read_connection(data_dir)
    except SidecarNotRunning as exc:
        print(str(exc))
        return 1

    results = _Results()
    results.run_sync("1. attach + health", lambda: step_health(conn))

    try:
        async with mcp_session(conn) as session:
            await results.run_async("2. ohlcv (live Binance)", step_ohlcv(session))
            await results.run_async("2b. ohlcv 4h (live Binance)", step_ohlcv_4h(session))
            reader = SseReader(conn)
            reader.start()
            reader.wait_connected(timeout=5.0)
            try:
                await results.run_async("3. show_chart -> viewer", step_show_chart(session))
                await results.run_async(
                    "4. crypto F&G (live Alternative.me)", step_fear_greed(session)
                )
                await results.run_async("5. search_symbols (live exchanges)", step_search(session))
                results.run_sync("6. SSE liveness", lambda: step_sse_liveness(reader))
            finally:
                reader.stop()
    except Exception as exc:  # a connect/teardown failure is one FAIL, not a crash
        results.items.append(StepResult("MCP session", classify_error(exc), _describe(exc)))

    print(format_report(results.items))
    print("\n" + MANUAL_CHECKLIST)
    return exit_code(results.items)


def main() -> int:
    # Windows consoles default to cp1252; force UTF-8 (replace on failure) so the
    # report can never die on a stray non-ASCII byte in an upstream error string.
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    return asyncio.run(_amain())


if __name__ == "__main__":
    sys.exit(main())
