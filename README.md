# market-analyser

![The viewer showing MSFT daily candlesticks with an agent-drawn EMA(20), a labelled
R1 resistance level and highlighted hammer / engulfing / star candlestick
patterns](docs/images/hero.png)

A desktop **market-analysis workbench you drive by talking to an AI agent**, built around one
local **Python sidecar** that turns market data into indicators, patterns, backtests, forecasts
and on-chain reads. The sidecar exposes that single capability set **twice, on one loopback
port**, and two consumers sit over it:

- **Claude Code (CLI)** — the **control surface**. 59 MCP tools over Streamable HTTP at `/mcp`.
  You ask in English; it calls tools ([ADR-0015](docs/architecture/adrs/0015-claude-code-primary-control-surface.md)).
- **Electron viewer** (optional, attachable) — **display only**. It subscribes to the sidecar's
  SSE stream and draws whatever the agent asked for; it never reaches the network except to talk
  to its own sidecar.

The sidecar is **consumer-agnostic**: it answers a tool call the same way whether an agent or a
window asked, and it runs **standalone** ([ADR-0016](docs/architecture/adrs/0016-standalone-sidecar-mode.md))
— an agent works with the window closed, and closing the window never kills your session. That
one abstraction is what lets a chat prompt and a chart share a single analysis codebase.

| | | |
|---|---|---|
| [![NVDA daily bars with confirmed classical chart patterns outlined - rising wedge, inverse head and shoulders, double top, symmetrical and ascending triangles - each with its measured-move target](docs/images/gallery/chart.png)](docs/reference/mcp-tools.md) | [![A backtest result: metrics row, an equity curve coloured green in profit and red in drawdown, and the trade log beneath](docs/images/gallery/backtest.png)](docs/reference/mcp-tools.md) | [![An advisory recommendation card reading 'flat - no actionable edge' with conviction 0.00, the reasons why, and a table auditing every gate the call had to pass](docs/images/gallery/advisory.png)](docs/reference/mcp-tools.md) |
| *analyse* | *backtest* | *advise — or decline to* |

Ask for "AAPL daily with a 20-EMA and any candlestick patterns", "backtest this RSI strategy over
the last two years", or "what's my P&L on this DeFi wallet" — the answer is computed on your
machine and drawn on screen. **Full tool, route and event catalogue: [`docs/reference/`](docs/reference/)**
— generated from the live sidecar and CI-gated, so it cannot drift.

> **Nothing in this app places an order.** Every surface is read-only research or labeled advisory;
> the one layer allowed to say *buy* holds no keys, and trade execution is a designed-but-unbuilt
> arc ([ADR-0025](docs/architecture/adrs/0025-trade-execution-feasibility.md)). There is no broker
> connection anywhere in this repository.

> **Status: pre-1.0, in active development.** Both halves run: the sidecar serves 59 MCP tools,
> 29 REST operations and 28 SSE event kinds, and the Electron viewer ships fourteen views over them.
> The MCP tool surface and the REST contract may still change between releases — stability begins
> at 1.0.0. End-user installers are not yet published. See
> [`docs/architecture/plans/`](docs/architecture/plans/) for what's in flight.

> This README is the entrypoint for developers cloning the repo. Design decisions live under
> [`docs/architecture/`](docs/architecture/) (ADRs, plans, and the living behavioural
> [`specs/`](docs/architecture/specs/)); the generated API reference lives under
> [`docs/reference/`](docs/reference/).

---

## Why it's built this way

The point of that split: the **agent is the control surface**, not a chat box bolted onto a GUI.
You steer with natural language; the viewer is a windshield, not a cockpit. That is why the
sidecar does all the thinking — fetching market data, computing indicators, running backtests,
talking to on-chain RPCs — and the viewer does only display. Every capability is reachable
without the window ever opening.

Everything downstream is shaped by two non-negotiables that come with the trading domain: **no lookahead bias** (a decision at bar *i* only sees bars up to *i*) and **determinism** (same inputs → byte-identical outputs). These aren't style preferences — a backtest that peeks at the future or drifts between runs is worse than useless because it looks confident.

---

## What it does

Version **0.26.0**. The surface today, grouped by what you'd ask for:

**See a chart.** OHLCV candlesticks for one symbol at a time across `15m`/`1h`/`4h`/`1d`/`1w`/`1mo`. Quotes route per symbol to Yahoo Finance, Binance, or Coinbase (exchange pairs like `BTCUSDT` go to Binance/Coinbase spot); the first fetch backfills, and everything after serves from a local SQLite cache with scroll-left lazy history. The agent can draw on it live — trendlines, level markers, pattern highlights — and those annotations persist across restarts.

**Read the technical condition.** Trailing (anti-lookahead) indicators, Japanese candlestick patterns, classical chart patterns (head-and-shoulders, double tops/bottoms, triangles, wedges — with a forming→confirmed lifecycle), Ichimoku, volume-weighted support/resistance, Fibonacci/pivot levels, momentum divergences, market-structure reads, and a one-shot `condition_snapshot`. Facts only — the analysis surface never says buy or sell.

**Test a strategy.** Nine strategies ship (`rsi`, `rsi_stop`, `bollinger`, `macd`, `ema_cross`, `supertrend`, `donchian`, `ichimoku`, `chart_pattern_breakout`), each a pure `generate_signals(bars, params)` module (flat/long/**short**) with a typed `Params` model. The backtest engine produces an equity curve, trade log, and extended metrics (Sharpe/Sortino/Calmar/profit factor/…), long and short, plus rolling walk-forward validation — deterministic and cross-process byte-identical modulo run provenance.

**Get a forecast, or a call.** One `forecast` tool, three kinds, all read-only conditions. `volatility` predicts realised per-bar magnitude with a 1-sigma band, scored by QLIKE against EWMA + persistence baselines — the sizing and stop-distance read. `regime` predicts the next trend×volatility state (`up_quiet`, `down_volatile`, …) as a distribution, Brier-scored against a persistence baseline. `direction` survives as the *demoted* kind ([ADR-0070](docs/architecture/adrs/0070-non-directional-forecast-targets.md)/[ADR-0071](docs/architecture/adrs/0071-advisor-non-directional-inputs-and-direction-demotion.md)): a calibrated up/down/flat probability per horizon (1/5/21 bars on `1d`), each horizon **independently** gated by walk-forward-beats-baseline, shipping `null` with its validation basis when the gate fails — an honest "no edge" is a normal answer here, not a bug. Every kind draws on the same causal feature ladder (price/indicators plus BTC cycle and lag-1-joined exogenous series — Fear & Greed, dominance, funding, open interest, MVRV) and names its tier, inputs and top permutation-importance drivers.

The **advisor** is the one layer allowed to turn conditions into a recommendation ([ADR-0029](docs/architecture/adrs/0029-advisory-recommendation-boundary.md)): `recommend` fuses snapshot + live signal + walk-forward edge + forecast into a labeled call (direction, entry/stop/target, conviction, rationale, basis) or an honest flat; `technical_read` is the lesser tier ([ADR-0068](docs/architecture/adrs/0068-technical-read-advisory-tier.md)) — one indicator's mechanical direction, no conviction, no levels. `get_track_record` scores the advisor's own past calls path-dependently against realized price (did the stop or a target hit first) with a Brier score ([ADR-0075](docs/architecture/adrs/0075-recommendation-outcome-attribution.md)). Advisory only — it holds no keys and places no orders.

**Analyse a DeFi wallet.** Paste an EVM address to discover decoded positions across Ethereum / Base / Arbitrum / Optimism (Zerion), enriched with deep on-chain LP state (tick range, in-range, uncollected fees) via direct RPC. Deterministic average-cost P&L is reconstructed by transaction replay with block-time pricing, realized/unrealized per position with vs-HODL for LPs — and positions the replay can't fully book are flagged `incomplete` with the reason named, never guessed. On top of that: `defi_risk` reads Aave health factor, liquidation distance and seeded Monte-Carlo scenario probabilities as conditional facts ([ADR-0037](docs/architecture/adrs/0037-defi-position-risk-forecast.md)); `defi_fundamentals` reads keyless DefiLlama token/protocol fundamentals with a deep Aerodrome tier over Base `eth_call` ([ADR-0102](docs/architecture/adrs/0102-defi-token-fundamentals-source.md)); and `scan_pool_discrepancies` screens configured DEX pools for cross-pool price gaps **net of cost**, priced from executable quotes rather than spot reserves ([ADR-0080](docs/architecture/adrs/0080-executable-quote-pricing-concentrated-liquidity.md)).

**Get alerted, and screen.** Persisted condition watches (indicator threshold / pattern / strategy signal) run in-sidecar on closed bars and fire edge-triggered, condition-only alerts to a viewer toast and an agent polling leg; a parallel **DeFi position monitor** re-reads watched concentrated-liquidity LPs on-chain and fires once a position has been continuously out of range past a dwell threshold ([ADR-0093](docs/architecture/adrs/0093-defi-position-monitor-dwell-triggered.md)). `scan_watchlist` ranks a supplied symbol list by squeeze, gainers, momentum or a composite `quality_rank` over cached bars ([ADR-0095](docs/architecture/adrs/0095-watchlist-scan-fanout-harness.md), [ADR-0096](docs/architecture/adrs/0096-screening-quality-rank-conditions-side.md)), and `sector_rotation` ranks self-defined crypto sectors by equal-weighted constituent momentum. A TradingView screener, news + per-headline sentiment, crowd sentiment (StockTwits / Reddit / X), Polymarket prediction-market odds with a convergence screener, and an `event_calendar` of dated forward facts — FOMC/FRED macro, Finnhub earnings, exchange listings by keyless self-diff ([ADR-0107](docs/architecture/adrs/0107-event-calendar-composed-source.md)) — round out the read-only signal breadth.

**Draw on it, and be read back.** The viewer's drawing dock and the agent share one annotation layer with provenance-scoped edit rights ([ADR-0091](docs/architecture/adrs/0091-chart-annotation-layer.md)): the agent writes trendlines, levels and pattern highlights, the user draws by hand, and `get_chart_drawings` lets the agent **read what you drew** — trendlines, rays, rectangles, fib grids, long/short position boxes, range measures — and reason about it ([ADR-0099](docs/architecture/adrs/0099-user-drawing-readback-and-advisory-positions.md)). Drag-selected ranges and bar clicks reach the agent the same way.

All of this is reachable as **59 MCP tools** (pinned by an exhaustive registration test; several verbs are deliberately consolidated behind a discriminating `kind`/`source`/`rank_by` argument rather than fanned out one tool per read — [ADR-0104](docs/architecture/adrs/0104-mcp-tool-surface-granularity.md)) and, where a view exists, through the Electron tabs. The full, auto-generated catalogue — every tool, route, and event with its parameters and payload shapes — is at [`docs/reference/`](docs/reference/) ([ADR-0064](docs/architecture/adrs/0064-generated-sidecar-api-reference.md)).

---

## Architecture

### The big picture

Two processes, one loopback port, a hard display/logic boundary. The agent and the viewer authenticate with **different bearer tokens** and reach **different transports** on the same sidecar.

```mermaid
flowchart LR
  user["Human at keyboard"]
  agent["Claude Code (CLI)<br/>— built-in MCP client —<br/>the control surface"]

  subgraph desktop["Electron viewer (optional, attachable)"]
    main["main process<br/>supervisor · IPC · lockfile attach"]
    renderer["renderer<br/>React · lightweight-charts<br/>SSE subscriber · annotation poll"]
    main --> renderer
  end

  subgraph sidecar["Python sidecar (standalone process)"]
    mcp["/mcp — 59 MCP tools<br/>(Streamable HTTP)"]
    routes["renderer HTTP routes (29)<br/>/ohlcv /quote /backtests /news<br/>/defi /watches /alerts /settings<br/>/track_record /user_drawings /ui_events<br/>/events (SSE) /healthz"]
    bus["event bus<br/>(neutral core, per-subscriber queue)"]

    provider["MarketDataProvider<br/>cache-aware · as_of-gated · per-symbol routing"]
    analysis["analysis/ — indicators, patterns,<br/>levels, volume, cycles, snapshot"]
    backtest["backtest/ — engine · metrics ·<br/>walk-forward · live-signal eval"]
    strategies["strategies/ — 9 modules<br/>flat/long/short"]
    forecast["forecast/ — volatility ·<br/>regime · (demoted) direction"]
    advisor["advisor/ — labeled<br/>Recommendation"]
    alerts["alerts/ — in-sidecar watch scheduler<br/>(conditions + DeFi position dwell)"]
    defi["defi/ — wallet discovery, LP state,<br/>tx-replay P&L, risk, fundamentals"]
    portfolio["portfolio/ — cross-venue<br/>aggregation"]
    prediction["prediction/ — prediction-market<br/>odds + convergence"]
    drawings["user_drawings/ · annotations/ · ui_events/<br/>two-source chart layer + readback"]

    cache[("SQLite (12 tables)<br/>bars · annotations · backtest_runs<br/>metric_points · watches · alerts<br/>defi_tx · price_snapshots · advice_ledger<br/>defi_position_watches/_alerts · listing_snapshots")]
    adapters["data adapters (30+)<br/>Yahoo · Binance · Coinbase · TradingView<br/>RSS news · StockTwits · Reddit · social<br/>Fear&Greed · CoinGecko · CoinMetrics<br/>Zerion · DefiLlama · Aave · Aerodrome · Alchemy<br/>Polymarket · FRED · FOMC · Finnhub · listings"]

    mcp --> analysis & backtest & forecast & advisor & defi & portfolio & prediction & drawings & provider
    routes --> provider
    routes --> defi
    routes --> drawings
    mcp -.->|publish| bus
    backtest -.->|publish| bus
    defi -.->|publish| bus
    alerts -.->|publish| bus
    bus -->|SSE dispatch| routes
    backtest --> strategies
    forecast --> analysis
    advisor --> forecast & backtest & analysis
    portfolio --> defi
    alerts --> provider
    provider --> cache
    provider --> adapters
  end

  user -->|types prompts| agent
  user -->|watches charts| renderer
  agent -->|"MCP · Bearer: mcp-secret"| mcp
  renderer -->|"HTTP + SSE · Bearer: renderer-secret"| routes
  main -.->|spawn or attach via lockfile| sidecar
  adapters -->|HTTPS · resilient client| upstreams[("External upstreams")]
```

**The seams that matter** (each is a swappable boundary, not an accident):

| Seam | Contract | Why it's a boundary |
| --- | --- | --- |
| Agent ↔ sidecar | MCP Streamable HTTP at `/mcp`, long-lived `mcp-secret.json` bearer | The agent is the primary driver; the renderer is never in the loop for agent reads/writes ([ADR-0014](docs/architecture/adrs/0014-mcp-as-second-sidecar-protocol.md)). |
| Renderer ↔ sidecar | HTTP + SSE to `127.0.0.1` only, per-launch bearer, always via `desktop/renderer/api/client.ts` | CSP pins `connect-src` to loopback; the renderer never learns the MCP secret and never calls a third party ([ADR-0002](docs/architecture/adrs/0002-ipc-local-http.md)). |
| Sidecar ↔ data sources | `MarketDataProvider` Protocol; adapters plug in behind it | Callers never know what's behind `/ohlcv` — Yahoo, Binance, Coinbase, or cache ([ADR-0007](docs/architecture/adrs/0007-market-data-provider.md), [ADR-0031](docs/architecture/adrs/0031-data-source-adapter-contract.md)). |
| Live vs. historical | every provider method takes `as_of: datetime \| None` | Live callers pass `None`; backtest callers pass a fixed time and the data layer never reaches past it. This is the anti-lookahead guarantee, enforced at the data layer. |

### How one agent turn flows

The canonical loop: you ask, the agent calls a tool, the sidecar computes and publishes an event, the open viewer redraws. If no viewer is open, the compute still happens — the event is simply dropped (agent-only mode).

```mermaid
sequenceDiagram
  autonumber
  participant U as You
  participant C as Claude Code (MCP)
  participant S as Sidecar
  participant P as MarketDataProvider
  participant B as Event bus
  participant V as Viewer (if open)

  U->>C: "show AAPL 1d with EMA20 and mark any hammers"
  C->>S: MCP get_ohlcv + analyze_symbol + show_chart
  S->>P: bars(AAPL, 1d, as_of=None)
  alt cache hit
    P-->>S: cached bars
  else miss
    P->>P: fetch upstream, backfill cache
    P-->>S: fresh bars
  end
  S->>S: compute EMA20 + candlestick scan (trailing only)
  S->>B: publish chart.show v1
  B-->>V: SSE envelope
  V-->>U: chart re-renders (~1s)
  S-->>C: tool result (data + event_published)
  C-->>U: natural-language summary
```

### The request lifecycle & the anti-lookahead seam

A single chart request resolves through the provider, which is the only component that decides *cache vs. fetch* and the only one that ever sees `as_of`. Backtests reuse the exact same provider — they just pass a fixed `as_of`, so the historical path is provably the same code as the live path with the clock pinned.

```mermaid
flowchart TD
  req["request: (symbol, timeframe, as_of)"] --> route{"caller"}
  route -->|live: as_of=None| prov["MarketDataProvider"]
  route -->|backtest: as_of=fixed| prov
  prov --> hit{"cache covers range?"}
  hit -->|yes| serve["serve from SQLite bars"]
  hit -->|no| sel["source selector<br/>(per-symbol routing)"]
  sel --> fetch["adapter fetch (resilient HTTP:<br/>TTL cache · retry · backoff · concurrency cap)"]
  fetch --> store["write bars to cache"]
  store --> serve
  serve --> guard["as_of guard:<br/>drop any bar with ts > as_of"]
  guard --> out["bars returned"]
```

That `as_of` guard is why the same `MarketDataProvider` can safely back both a live quote and a walk-forward backtest — the historical caller cannot see a bar that hadn't closed yet.

### Where the state lives

The sidecar persists to one SQLite database (Alembic-migrated) and three `0600` files in the user-data dir:

- **SQLite** (`cache.sqlite`) — twelve Alembic-migrated tables: `bars`, `annotations`, `backtest_runs`, `metric_points`, `watches`, `alerts`, `defi_tx`, `price_snapshots`, `advice_ledger` (the advisor's append-only recommendation ledger), `defi_position_watches` + `defi_position_alerts`, and `listing_snapshots` (the keyless exchange-listing self-diff). Single-writer, which falls out of single-instance enforcement.
- **`sidecar.lock`** — per-launch: pid, port, renderer bearer, process-create-time (for liveness cross-check). How the viewer attaches ([ADR-0016](docs/architecture/adrs/0016-standalone-sidecar-mode.md)).
- **`mcp-secret.json`** — the long-lived MCP bearer, rotatable from Settings.
- **`secrets.json`** — optional third-party API keys ([ADR-0038](docs/architecture/adrs/0038-third-party-api-key-storage.md)); values are never logged and never returned by any endpoint.

The full process/component map, cold-start-vs-attach lifecycle, and out-of-band recovery sequences are diagrammed in [`docs/architecture/diagrams/claude-cli-driven-architecture.md`](docs/architecture/diagrams/claude-cli-driven-architecture.md).

---

## Requirements

- **Python ≥ 3.12** and **[uv](https://docs.astral.sh/uv/)** for the sidecar
- **Node.js ≥ 20** with **pnpm ≥ 9** for the desktop workspace
- **Windows / macOS / Linux** — all supported by `electron-builder`

## Quickstart

```bash
git clone <repo-url> market-analyser
cd market-analyser
uv sync          # Python sidecar deps
pnpm install     # desktop workspace deps (root + desktop/)
pnpm dev         # run the app in dev mode
```

`pnpm dev` runs four watchers concurrently — Electron main, preload bridge, the Vite renderer (`http://localhost:5173`), and the Electron app once those are ready. On launch the main process either **attaches** to an already-running sidecar (via the lockfile) or **spawns** one, which binds a free `127.0.0.1` port, prints `PORT=<n>`, and answers `/healthz` before the window opens. Closing the viewer does **not** stop a standalone sidecar.

### Running the sidecar standalone

The canonical agent-driven mode — or for debugging the API in isolation:

```bash
# PowerShell: $env:MARKET_ANALYSER_SECRET = "..."
export MARKET_ANALYSER_SECRET=$(openssl rand -hex 32)
uv run python -m market_analyser.api --port=8765

curl http://127.0.0.1:8765/healthz
curl -H "Authorization: Bearer $MARKET_ANALYSER_SECRET" \
  "http://127.0.0.1:8765/ohlcv?symbol=AAPL&timeframe=1d&start=2025-01-01T00:00:00&end=2026-01-01T00:00:00"
```

`/mcp` uses the separate long-lived bearer in `mcp-secret.json` (rotated from Settings). Pass `--port=0` to let the OS pick a port.

### Pointing Claude Code at it

To drive the app from an agent, point Claude Code's MCP config at the running sidecar's `/mcp` with the `mcp-secret.json` bearer. A repo-local `.mcp.json` is the canonical project-scoped config (gitignored — it carries the bearer). **`pnpm dev:all` writes `.mcp.json` automatically** from the live `sidecar.lock` + `mcp-secret.json` on every boot, so there's no port/bearer juggling.

### Packaging

```bash
pnpm package:win    # NSIS installer under desktop/release/
pnpm package:mac    # DMG
pnpm package:linux  # AppImage
```

The installer bundles `src/market_analyser/` as `extraResources` so the runtime sidecar ships next to the Electron app.

---

## Configuration

The sidecar takes an optional `--config <path>` (a JSON file); development defaults are sensible. The one key today is `db_path` (default `<user-data-dir>/market-analyser/cache.sqlite`).

### Secrets

**The core app needs no secrets.** Charts, backtests, strategies, TradFi/technical analysis, and forecasting all work with zero keys — the only two tokens involved are internal bearers the app generates and manages itself.

Every key below is **optional** and unlocks **one specific data source**; if it's absent, only that source returns a typed "no key configured" error (or degrades to empty, where the tool composes several sources) and nothing else breaks.

| Key | Unlocks |
| --- | --- |
| `zerion_api_key` | DeFi wallet discovery + transaction history (`scan_wallet`, `compute_wallet_pnl`, `POST /defi/*`). Free Developer tier at <https://zerion.io/api>. |
| `eth_rpc_url` / `base_rpc_url` | On-chain reads (`eth_call`) for deep Uniswap-v3 LP state and pool-discrepancy scans, on Ethereum / Base. Any JSON-RPC endpoint. |
| `binance_read_api_key` + `binance_read_api_secret` | Read-only Binance account leg of cross-venue portfolio aggregation. Read scope only — **never a trade key** ([ADR-0044](docs/architecture/adrs/0044-trade-secret-store.md) keeps trade keys in a separate OS keychain). |
| `alchemy_prices_key` | DeFi P&L historical-price fallback for tokens DefiLlama can't price ([ADR-0081](docs/architecture/adrs/0081-defi-pnl-wallet-total-gap.md)). |
| `fred_api_key` | The CPI/PCE release-date leg of `event_calendar(category="macro")` ([ADR-0107](docs/architecture/adrs/0107-event-calendar-composed-source.md)). Absent, the macro read degrades to FOMC-only. Free self-serve at <https://fred.stlouisfed.org/docs/api/api_key.html>. |
| `finnhub_api_key` | The earnings leg of `event_calendar(category="earnings")` ([ADR-0107](docs/architecture/adrs/0107-event-calendar-composed-source.md)). Absent, that one category returns empty and the macro/listings categories still work. Free tier at <https://finnhub.io>. |
| `reddit_client_id` + `reddit_client_secret` | `sentiment(source="reddit")` via OAuth `client_credentials` against `oauth.reddit.com` ([ADR-0105](docs/architecture/adrs/0105-reddit-keyed-oauth-access-path.md)). The keyless JSON path is IP-blocked from many networks, so this pair is effectively required for the Reddit source. |
| `lunarcrush_api_key` | `sentiment(source="x")` — X/Twitter social sentiment ([ADR-0103](docs/architecture/adrs/0103-social-x-sentiment-source.md)). **Shipped inert:** LunarCrush's free tier returns `402` on every v4 endpoint, so this source needs a paid plan to return anything. |
| `graph_api_key` | Reserved — no live consumer yet. |

**Where a key resolves from** ([ADR-0038](docs/architecture/adrs/0038-third-party-api-key-storage.md), [`persistence/secrets.py`](src/market_analyser/persistence/secrets.py)) — one store, one override, in order:

1. **Env override** `MARKET_ANALYSER_<KEY>` (the key uppercased, e.g. `MARKET_ANALYSER_BASE_RPC_URL`) — wins if non-empty.
2. **`secrets.json`** — the canonical `0600` file at `<user-data-dir>/secrets.json`, written by the Settings page / `POST /settings/secret`, surviving restarts.
3. Otherwise **unset** — a typed error, never a silent fallback.

A repo-root **`.env`** (dev checkout only, gitignored) is *not* a third store: at startup the sidecar loads it into the `MARKET_ANALYSER_*` env (`override=False`; **packaged builds ship no `.env`**), which just feeds layer 1. So `.env` and `secrets.json` carry the same keys — `.env` uses the `MARKET_ANALYSER_<UPPER>` form, `secrets.json` uses the bare key. See [`.env.example`](.env.example). One-off scripts must read via the real `SecretsStore`, never a bespoke bare env var.

> The two internal bearers you never set by hand: **`MARKET_ANALYSER_SECRET`** (per-launch renderer bearer, generated by the Electron supervisor, never persisted) and **`mcp-secret.json`** (long-lived MCP bearer under the user-data dir). You only set `MARKET_ANALYSER_SECRET` yourself when running the sidecar [standalone](#running-the-sidecar-standalone).

---

## Project structure

```
market-analyser/
├── src/market_analyser/          # Python sidecar
│   ├── api/                      # FastAPI app, routes, MCP server + one module per MCP tool, lockfile
│   ├── events/                   # neutral SSE event bus + typed envelope registry (no api dependency)
│   ├── contracts/                # Strategy contract (Signal, BaseParams, META, discover())
│   ├── strategies/               # 9 strategy modules
│   ├── backtest/                 # engine (flat/long/short) + metrics + walk-forward + live-signal eval
│   ├── analysis/                 # indicators, candlestick + chart patterns, levels, volume, cycles, snapshot
│   ├── forecast/                 # causal features, calibrated direction model, registry, walk-forward gate
│   ├── advisor/                  # Recommendation model + fuse() (the one sanctioned recommend layer)
│   ├── attribution/              # scores past recommendations against realized price (ADR-0075)
│   ├── alerts/                   # watch evaluators + edge reducer + in-sidecar scheduler
│   ├── defi/                     # wallet discovery, scan job, deep LP enrichment, tx-replay P&L, risk
│   ├── portfolio/                # cross-venue aggregation (Binance read + DeFi + manual file)
│   ├── prediction/               # prediction-market odds + convergence screening
│   ├── annotations/              # the agent's half of the two-source chart layer (ADR-0091)
│   ├── user_drawings/            # read-only mirror of what the USER drew (ADR-0099)
│   ├── ui_events/                # viewer gestures (range drags, bar clicks) the agent polls
│   ├── data/                     # MarketDataProvider Protocol, timeframe/metric registries, adapters/
│   ├── persistence/              # SQLite engine, Alembic migrations, SecretsStore
│   ├── apiref/                   # introspects the live sidecar → generates docs/reference/ (ADR-0064)
│   ├── specs/                    # structural gate for docs/architecture/specs/ (ADR-0106)
│   ├── cli.py                    # `market-analyser strategies list` etc.
│   └── config.py                 # AppConfig (paths, defaults)
│
├── desktop/                      # pnpm workspace: Electron + React + TypeScript
│   ├── electron/                 # main process, sidecar supervisor, IPC, preload bridge
│   ├── renderer/                 # React (Vite + lightweight-charts): views, components, hooks, typed api client
│   ├── shared/                   # IPC channels, Zod schemas, types used both sides
│   └── tests/                    # Playwright e2e specs
│
├── tests/                        # pytest tests (mirrors src/ layout)
├── docs/architecture/            # ADRs, plans, diagrams, roadmap
│   └── specs/                    # living per-subsystem behavioural contracts, reconciled at plan close
├── docs/reference/               # GENERATED API reference (CI-gated; do not hand-edit)
├── .claude/skills/               # Project-specific Claude Code skills
└── pyproject.toml / package.json / pnpm-workspace.yaml
```

`runs/` (gitignored) holds backtest, analysis, DeFi, and advice artifacts. `positions/` (gitignored) holds the DeFi analyst's positions file.

---

## Development

### Python sidecar

```bash
uv run pytest                 # unit tests with coverage
uv run pytest -m network      # tests that hit the live network (off by default)
uv run ruff check src tests   # lint
uv run ruff format src tests  # format
uv run mypy                   # strict type-check
pnpm gen:api-docs             # regenerate docs/reference/ from the live sidecar
pnpm gen:api-docs:check       # CI check that the committed reference is in sync
pnpm specs:check              # structural gate on docs/architecture/specs/ (ADR-0106)
```

### Desktop

Only `dev`, `build`, `test` and `typecheck` are forwarded to the workspace root; the rest live in
`desktop/`, so run them from there (or prefix `pnpm --filter desktop`).

```bash
# forwarded to the root:
pnpm typecheck                # five tsconfigs: renderer, main, preload, test, e2e
pnpm test                     # desktop `test:all` — Jest renderer + Jest main
pnpm build                    # build main, preload and renderer bundles

# desktop/ only:
cd desktop
pnpm lint                     # ESLint across electron/, renderer/, shared/
pnpm test                     # Jest renderer alone
pnpm test:main                # Jest main process alone
pnpm test:e2e                 # Playwright (requires `pnpm build` first)
pnpm gen-types                # regenerate TS types from the sidecar's Pydantic models
pnpm gen-types:check          # CI check that committed types are in sync
```

`pnpm smoke` drives one path through every shipped layer against live upstreams and prints PASS / FAIL / UPSTREAM-DOWN per step.

### Non-negotiables

These apply to every change (also in [`CLAUDE.md`](CLAUDE.md)):

- **No lookahead bias.** Decisions at bar `i` only see `bars[0..=i]`; indicators are trailing, never centered.
- **Determinism.** Same inputs → byte-identical outputs (modulo documented run provenance). No `set` iteration, no wall-clock reads, no unseeded randomness in the financially-meaningful path.
- **No secrets in code or logs.** Bearers and IPC secrets are never persisted (except `mcp-secret.json` under the user-data dir) and never logged.
- **Validate at boundaries.** Pydantic at the sidecar HTTP boundary, Zod at the IPC boundary; don't re-validate inside trusted paths.
- **Conditions are facts, decisions are the user's.** Analyst surfaces report conditions; only the `advisor` layer may recommend, and it never acts.

### Commit style & versioning

Conventional commits, enforced by `commitizen` + a `commit-msg` Husky hook. Implementers commit per phase; **pushes are user-driven** and CI runs on push and tag.

Semantic versioning, held in the `0.x` band until the public surface (MCP tools + REST contract) is declared stable. The single source of truth is `pyproject.toml` `[project].version` (currently **0.26.0**); `desktop/package.json` is synced from it. Bumps run **once per shipped plan** in the architect's close ceremony via `uv run cz bump` (`feat` → minor, `fix` → patch), which writes both files and tags `vX.Y.Z`. `major_version_zero = true` keeps a breaking change to a minor bump pre-1.0. See [ADR-0087](docs/architecture/adrs/0087-versioning-and-release-cadence.md).

---

## Roadmap

Direction lives in [`docs/architecture/roadmap.md`](docs/architecture/roadmap.md); in-flight plans are indexed in [`docs/architecture/plans/README.md`](docs/architecture/plans/README.md).

The app is evolving from read-only research + decision-support toward **contained, gated decision-execution**. Of the user-approved program (Plans 0036–0046), four pillars have shipped: the **forecasting** pillar (since pivoted to non-directional volatility + regime targets, with direction demoted — [ADR-0070](docs/architecture/adrs/0070-non-directional-forecast-targets.md)/[ADR-0071](docs/architecture/adrs/0071-advisor-non-directional-inputs-and-direction-demotion.md)), the **advisory layer** + its UI + its own scored track record, **prediction markets** (Polymarket odds, convergence screening, on-chart market links), and the **portfolio** pillar's data and risk halves (cross-venue aggregation, DeFi position risk) with its UI still in flight. Separate programs shipped in full alongside: crypto intelligence (cycle/derivatives/on-chain metric series, Binance klines, the v2 forecast feature set), DeFi analytics (P&L reconstruction, executable-quote pricing, position monitoring, fundamentals), watchlist alerting and screening, and the chart/UX chain. New direction now goes to **news & market investigation** — the composed `event_calendar` is its first shipped slice.

Still ahead: the whole **assisted, testnet-first execution** arc (Plans 0044–0046), which remains designed but unbuilt and is the most-gated work on the critical path.

The two principle crossings — *recommend* and *act* — are each contained to one gated layer (`advisor`, shipped; a future `trader`). The analyst surfaces keep their "conditions are facts" contract, every order will require explicit human confirmation, and execution stays testnet-only until the full loop is proven. **Auto-update** is deferred to a future packaging plan.

---

## Security model

- **Renderer is fully sandboxed** — `contextIsolation`, `sandbox`, no node integration, double-CSP (`<meta>` + response header), `connect-src` narrowed to `127.0.0.1`.
- **Sidecar binds `127.0.0.1` only**, never `0.0.0.0`.
- **Dual-bearer auth.** Renderer routes require the per-launch `MARKET_ANALYSER_SECRET`; `/mcp` requires the long-lived `mcp-secret.json` bearer. Both use constant-time comparison; `/healthz` is public.
- **Secrets live in process env or under the user-data dir, never in argv** — process listings never reveal them, and no secret is ever logged or returned by an endpoint.
- **No third-party network calls from the renderer** — all upstream data is fetched by the sidecar.

If you find a security issue, please open an issue with the `security` label rather than a public PR.

## License

[MIT](LICENSE) © 2026 Igor Konovalov.
