# market-analyser

A desktop **crypto chart-analysis and position-risk workbench you drive from Claude Code**. One
local **Python sidecar** turns exchange data into deterministic chart reads and risk arithmetic;
an AI agent calls it over MCP, and an Electron viewer draws what the agent shows. It answers one
question: *given this chart and this position, where is the thesis wrong, what is the risk in R,
and what is the next target.*

- **Claude Code (CLI)** is the **control surface**: MCP tools over Streamable HTTP at `/mcp`. You
  ask in English; it calls tools ([ADR-0015](docs/architecture/adrs/0015-claude-code-primary-control-surface.md)).
- **Electron viewer** (optional, attachable) is **display only**. It subscribes to the sidecar's
  SSE stream and draws whatever the agent asked for; it never reaches the network except to talk
  to its own sidecar.

The sidecar runs **standalone** ([ADR-0016](docs/architecture/adrs/0016-standalone-sidecar-mode.md)):
an agent works with the window closed, and closing the window never kills the session.

Ask "what's the trend on ETH", "what's my risk on this AAVE short" or "alert me if BTC closes
below 84k". The answer is computed on your machine and drawn on the chart. The MCP tools describe
themselves through `tools/list`.

> **Nothing in this app places an order.** Every surface is read-only analysis or labelled
> advisory risk arithmetic ([ADR-0029](docs/architecture/adrs/0029-advisory-recommendation-boundary.md)).
> No probabilities, no conviction scores, no trade keys, no broker connection anywhere in this
> repository.

> **Status: pre-1.0, single-owner tool.** The MCP tool surface and the REST contract may change
> between releases. End-user installers are not published. The aim is in
> [`docs/architecture/roadmap.md`](docs/architecture/roadmap.md); the decision behind the current
> shape is [ADR-0109](docs/architecture/adrs/0109-lean-refocus-crypto-chart-analysis.md).

---

## What it does

**See a chart.** Crypto spot and perpetual pairs (BTC/USDT primary), on a 1w / 1d / 4h working
ladder with 1h and lower on request. Symbols route Binance, then Coinbase, then a typed
`UnknownSymbol` error; Coinbase timeframes it does not serve are resampled in-house and labelled
`source_resampled`. The first fetch backfills; everything after serves from a local SQLite cache.
The chart is clean by default: candles, volume, levels, swing markers, an optional MA pair and one
hideable oscillator pane.

**Read the chart.** Deterministic, trailing (no-lookahead) reads: trend, momentum, support and
resistance, market structure, candlestick and classical chart patterns, divergences, volume, ATR
and a volatility regime, with `analyze_symbol` as the one-call read and
`multi_timeframe_analysis` across the ladder. Context reads (funding, open interest, MVRV, Fear &
Greed, BTC dominance, Polymarket odds) each carry an `evidence_tier`. Facts only: the agent does
the synthesis.

**Track positions and their risk.** A persisted positions store (side, entry, size, leverage,
margin mode, venue, invalidation, stop, targets, thesis), typed or read by the agent from an
exchange screenshot; screenshot intake recomputes notional, margin and the implied liquidation
and warns on a mismatch. `position_risk` returns 1R, current R, the structural invalidation and a
rule-based stop, distances in ATR and %, size for the account risk budget, the next structural
targets with R:R, isolated-margin liquidation for Binance USDⓈ-M and Bybit UTA, funding carry and
the higher-timeframe trend, and draws entry, stop, targets and liquidation on the chart.

**Get alerted.** Persisted watches run in the sidecar: level cross with hysteresis, confirmed
structure break, distance to stop or liquidation, funding extreme, indicator threshold and
pattern. Alerts are fingerprint-deduplicated with persisted state, so a restart neither repeats
nor loses one; critical alerts raise an OS notification.

**Draw on it, and be read back.** The agent and the viewer's drawing dock share one annotation
layer with provenance-scoped edit rights; `get_chart_drawings` lets the agent read what you drew
([ADR-0099](docs/architecture/adrs/0099-user-drawing-readback-and-advisory-positions.md)), and
range drags and bar clicks reach the agent the same way.

---

## Architecture

Two processes, one loopback port, a hard display/logic boundary. The agent and the viewer
authenticate with **different bearer tokens** and reach **different transports** on the same
sidecar.

```mermaid
flowchart LR
  user["Human at keyboard"]
  agent["Claude Code (CLI)<br/>chart-analyst skill"]

  subgraph desktop["Electron viewer (optional)"]
    renderer["renderer: Chart · Positions<br/>Alerts · Settings"]
  end

  subgraph sidecar["Python sidecar (standalone, 127.0.0.1)"]
    mcp["/mcp: MCP tools"]
    routes["HTTP routes + /events (SSE)"]
    analysis["analysis/: deterministic reads"]
    advisor["advisor/: positions, R, liquidation, carry"]
    alerts["alerts/: watch scheduler"]
    store[("SQLite cache<br/>bars · metrics · positions · watches · alerts")]
  end

  ext[("Binance · Coinbase · Bybit<br/>CoinMetrics · F&G · Polymarket")]

  user --> agent
  user --> renderer
  agent -->|"MCP · mcp-secret"| mcp
  renderer -->|"HTTP + SSE · per-launch bearer"| routes
  mcp --> analysis & advisor & alerts
  analysis & advisor & alerts --> store
  store -->|read-only HTTPS| ext
```

| Seam | Contract | Why it's a boundary |
| --- | --- | --- |
| Agent ↔ sidecar | MCP Streamable HTTP at `/mcp`, long-lived `mcp-secret.json` bearer | The agent is the primary driver ([ADR-0014](docs/architecture/adrs/0014-mcp-as-second-sidecar-protocol.md)). |
| Renderer ↔ sidecar | HTTP + SSE to `127.0.0.1` only, per-launch bearer, always via `desktop/renderer/api/client.ts` | CSP pins `connect-src` to loopback; the renderer never learns the MCP secret and never calls a third party ([ADR-0002](docs/architecture/adrs/0002-ipc-local-http.md)). |
| Sidecar ↔ data sources | `MarketDataProvider` Protocol; adapters behind it | Callers never know which exchange or the cache answered ([ADR-0007](docs/architecture/adrs/0007-market-data-provider.md)). |
| Live vs. historical | every provider method takes `as_of: datetime \| None` | A fixed `as_of` makes the cache the only source and no bar past it is returned: the no-lookahead seam, enforced in the data layer. |

### Where the state lives

One SQLite database (`cache.sqlite`, Alembic-migrated, single writer) and three `0600` files in
the user-data dir:

- **`sidecar.lock`**: per launch, holds the pid, port and renderer bearer; how the viewer attaches.
- **`mcp-secret.json`**: the long-lived MCP bearer, rotatable from Settings.
- **`secrets.json`**: optional third-party keys ([ADR-0038](docs/architecture/adrs/0038-third-party-api-key-storage.md)); values are never logged and never returned by any endpoint.

The component map and the attach lifecycle are in
[`docs/architecture/diagrams/claude-cli-driven-architecture.md`](docs/architecture/diagrams/claude-cli-driven-architecture.md).

---

## Requirements

- **Python ≥ 3.12** and **[uv](https://docs.astral.sh/uv/)** for the sidecar
- **Node.js ≥ 20** with **pnpm ≥ 9** for the desktop workspace
- **Windows / macOS / Linux**, all supported by `electron-builder`

## Quickstart

```bash
git clone <repo-url> market-analyser
cd market-analyser
uv sync          # Python sidecar deps
pnpm install     # desktop workspace deps (root + desktop/)
pnpm dev:all     # sidecar + viewer, and writes .mcp.json for Claude Code
```

On launch the Electron main process either **attaches** to a running sidecar (via the lockfile)
or **spawns** one, which binds a free `127.0.0.1` port and answers `/healthz` before the window
opens. Closing the viewer does **not** stop a standalone sidecar. `pnpm dev` runs the viewer
watchers alone.

### Running the sidecar standalone

```bash
export MARKET_ANALYSER_SECRET=$(openssl rand -hex 32)
uv run python -m market_analyser.api --port=8765

curl http://127.0.0.1:8765/healthz
curl -H "Authorization: Bearer $MARKET_ANALYSER_SECRET" \
  "http://127.0.0.1:8765/ohlcv?symbol=BTCUSDT&timeframe=1d&start=2026-01-01T00:00:00&end=2026-06-01T00:00:00"
```

`/mcp` uses the separate bearer in `mcp-secret.json`. `--port=0` lets the OS pick a port.

### Pointing Claude Code at it

Point Claude Code's MCP config at the sidecar's `/mcp` with the `mcp-secret.json` bearer. A
repo-local `.mcp.json` (gitignored, it carries the bearer) is the project-scoped config, and
`pnpm dev:all` writes it from the live lockfile on every boot.

### Packaging

```bash
pnpm --filter desktop package:win    # NSIS installer under desktop/release/
pnpm --filter desktop package:mac    # DMG
pnpm --filter desktop package:linux  # AppImage
```

---

## Configuration

The sidecar takes an optional `--config <path>` (a JSON file). The one key today is `db_path`
(default `<user-data-dir>/market-analyser/cache.sqlite`). Account equity and the default risk
percentage are account settings set through the `positions` tool.

### Secrets

**The app needs no secrets.** Charts, chart reads, position risk and alerts all work with zero
keys; the only tokens involved are internal bearers the app generates and manages itself.

| Key | Unlocks |
| --- | --- |
| `binance_read_api_key` + `binance_read_api_secret` | Optional, read scope only. Lets the sidecar fetch Binance's signed USDⓈ-M leverage-bracket table so isolated-mode liquidation is exchange-exact; without it a bundled table is used and the figure is labelled `estimate`. **Never a trade key.** |

Keys retired by the 2026-12 prune (`zerion_api_key`, the RPC URLs, `alchemy_prices_key`, the Reddit, LunarCrush, FRED and Finnhub keys) are ignored if an older `secrets.json` still carries them, and dropped on the next write.

**Where a key resolves from** ([ADR-0038](docs/architecture/adrs/0038-third-party-api-key-storage.md), [`persistence/secrets.py`](src/market_analyser/persistence/secrets.py)), in order:

1. **Env override** `MARKET_ANALYSER_<KEY>` (the key uppercased, e.g. `MARKET_ANALYSER_BINANCE_READ_API_KEY`), if non-empty.
2. **`secrets.json`**: the `0600` file at `<user-data-dir>/secrets.json`, written by the Settings page / `POST /settings/secret`.
3. Otherwise **unset**: a typed error, never a silent fallback.

A repo-root **`.env`** (dev checkout only, gitignored) is *not* a third store: at startup the sidecar loads it into the `MARKET_ANALYSER_*` env (`override=False`; **packaged builds ship no `.env`**), which feeds layer 1. See [`.env.example`](.env.example).

> The two internal bearers you never set by hand: **`MARKET_ANALYSER_SECRET`** (per-launch renderer bearer, generated by the Electron supervisor, never persisted) and **`mcp-secret.json`** (long-lived MCP bearer). You only set `MARKET_ANALYSER_SECRET` yourself when running the sidecar [standalone](#running-the-sidecar-standalone).

---

## Project structure

```
market-analyser/
├── src/market_analyser/          # Python sidecar
│   ├── api/                      # FastAPI app, routes/, mcp_tools/ (one module per tool), lockfile
│   ├── data/                     # MarketDataProvider, routing, resampling, metric series, adapters/
│   ├── analysis/                 # trend, levels, structure, patterns, divergences, volume, volatility
│   ├── advisor/                  # positions, intake checks, R math, liquidation, carry (advisory)
│   ├── alerts/                   # watch kinds, evaluators, scheduler
│   ├── events/                   # neutral SSE event bus + typed envelopes
│   ├── annotations/              # the agent's half of the chart layer
│   ├── user_drawings/            # read-only mirror of what the user drew
│   ├── ui_events/                # viewer gestures the agent polls
│   ├── persistence/              # SQLite engine, Alembic migrations, repositories, SecretsStore
│   └── config.py
├── desktop/                      # pnpm workspace: Electron + React + TypeScript
│   ├── electron/                 # main process, sidecar supervisor, IPC, preload bridge
│   ├── renderer/                 # React + lightweight-charts: Chart, Positions, Alerts, Settings
│   ├── shared/                   # IPC channels, Zod schemas
│   └── tests/                    # Playwright e2e specs
├── tests/                        # pytest (mirrors src/)
└── docs/architecture/            # ADRs, plans, diagrams, research, roadmap
```

`runs/` and `positions/` are gitignored owner data. The Claude Code harness (skills, hooks,
`CLAUDE.md`) is kept outside this repository.

---

## Development

```bash
uv run pytest -m "not network"   # unit tests with coverage
uv run pytest -m network         # tests that hit live upstreams (off by default)
uv run ruff check                # lint
uv run ruff format --check       # format check
uv run mypy --strict src tests   # type-check

pnpm --filter desktop typecheck
pnpm --filter desktop lint
pnpm --filter desktop test
pnpm --filter desktop test:e2e         # Playwright (needs `pnpm build` first)
pnpm --filter desktop gen-types        # regenerate TS types from the sidecar's pydantic models
pnpm --filter desktop gen-types:check  # committed types in sync
```

`pnpm smoke` drives one path through the sidecar against live upstreams and prints PASS / FAIL /
UPSTREAM-DOWN per step.

### Non-negotiables

- **No lookahead.** A read at bar `i` sees only `bars[0..=i]`; indicators trail, never centre.
- **Determinism.** Same inputs, same output in every analysis and risk path: no `set` iteration,
  no wall-clock reads, no unseeded randomness.
- **Advisory only.** The sidecar computes facts and risk arithmetic; the agent synthesises. No
  probabilities, no conviction numbers, no orders.
- **Validate at boundaries.** Pydantic at the sidecar edge, Zod on IPC; trust inside.
- **No secrets in code or logs.**

### Commits and dependencies

Conventional commits, linted by `commitizen` at the `commit-msg` stage of
`.pre-commit-config.yaml`. Husky runs the format, typecheck and gen-types gates on commit and the
full lint, type, audit and test gate on push; pushes are owner-driven. Dependencies are pinned exactly with a 14-day release cooldown
([ADR-0012](docs/architecture/adrs/0012-dependency-cooldown.md),
[ADR-0013](docs/architecture/adrs/0013-pin-direct-dependencies.md)).

---

## Security model

- **Renderer is fully sandboxed**: `contextIsolation`, `sandbox`, no node integration, double CSP (`<meta>` + response header), `connect-src` narrowed to `127.0.0.1`.
- **Sidecar binds `127.0.0.1` only**, never `0.0.0.0`.
- **Dual-bearer auth.** Renderer routes require the per-launch `MARKET_ANALYSER_SECRET`; `/mcp` requires the `mcp-secret.json` bearer. Both use constant-time comparison; `/healthz` is public.
- **Secrets live in process env or under the user-data dir, never in argv**, and no secret is ever logged or returned by an endpoint.
- **No third-party network calls from the renderer**; all upstream data is fetched by the sidecar.

If you find a security issue, please open an issue with the `security` label rather than a public PR.

## License

[MIT](LICENSE) © 2026 Igor Konovalov.
