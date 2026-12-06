# 0116 — In-house TradingView scan payload (drop `tradingview-screener`)

> **Status:** done (2026-12-06) — `1da97e5` ph1 (in-house builder, parity-pinned on 18 golden wire bodies) → `383dc38` ph2 (dep dropped + CVE relock, pip-audit clean); ph3 live smoke green at close and `main` pushed. Mode 4: no blockers; confirmed the pre-existing crypto/forex `filter2` empty-result bug (followup).
> **Created:** 2026-12-06
> **Owner skill(s):** dev, human
> **Related ADRs:** [0009](../adrs/0009-rewrite-data-layer-in-house.md) (realized), [0019](../adrs/0019-external-http-adapter-resilience.md), [0007](../adrs/0007-market-data-provider.md), [0012](../adrs/0012-dependency-cooldown.md), [0013](../adrs/0013-pin-direct-dependencies.md)

## TL;DR

`tradingview-screener` has been removed from the PyPI index (simple + JSON API both 404 on 2026-12-06), so `uv lock` cannot resolve the project at all — which in turn blocks the CVE-driven cutoff bump the pre-push `pip-audit` gate needs (87 findings across anyio, certifi, filelock, mcp, msgpack, pyjwt, urllib3, virtualenv). We use the library **only as a payload/URL builder** — the HTTP call already goes through `ResilientHttpClient` (ADR-0019) and parsing is ours. Replace those ~30 lines with an in-house, pure payload builder that is **byte-identical** to what the library produces today (pinned by golden fixtures captured from the still-installed library before it is removed), drop the dependency, then land the CVE relock. No behavior change visible to the `screen` tool or the agent.

## Context & problem

- The adapter (`src/market_analyser/data/adapters/tradingview_screener.py`) imports `tradingview_screener.query.Query` and `tradingview_screener.column.col`, uses them to assemble a JSON body and the `https://scanner.tradingview.com/{market}/scan` URL, and never calls the library's own `requests` path.
- With the package gone from the index, every `uv lock`/`uv run` that re-resolves fails. The locked 3.2.0 wheel is still downloadable from files.pythonhosted.org, but the user rejected pinning it by direct URL or a git source as too risky (an orphaned artifact on a file host, and upstream has no `v3.2.0` git tag).
- ADR-0009 already says the data layer is ours; this dependency is the last third-party builder on a data path, and the code it saves us is trivial.

## Decision

Write a private, pure `build_scan_request(...) -> tuple[str, dict[str, Any]]` in a new `src/market_analyser/data/adapters/_tradingview_scan.py` that reproduces the library's 3.2.0 wire shape exactly (keys, key order, defaults including `symbols`, `options.lang`, the default `filter2` type clause, `sort` by `market_cap_basic desc`, `range`, `ignore_unknown_fields`, and the `is_primary` default filter that is **replaced** — not extended — when any condition is supplied). Our operator names map directly to TradingView's (`lt→less`, `lte→eless`, `gt→greater`, `gte→egreater`, `eq→equal`, `ne→nequal`). The adapter swaps its two imports for this builder; validation, column selection, cache key, and parsing are untouched. We rejected pinning the orphaned wheel URL (supply-chain trust in an artifact PyPI no longer indexes) and a git source (no matching tag; a moving target), per the user's call. No new ADR — this realizes ADR-0009 and the rejected alternatives are recorded here.

## Architecture diagram

```mermaid
flowchart LR
    subgraph sidecar[Python sidecar]
        tool[screen MCP tool] --> prov[MarketDataProvider]
        prov --> adapter[TradingViewScreenerAdapter<br/>validate / columns / parse]
        adapter --> builder[_tradingview_scan.build_scan_request<br/>NEW, pure]
        adapter --> http[ResilientHttpClient]
    end
    http -->|POST JSON| tv[(scanner.tradingview.com/&lbrace;market&rbrace;/scan)]
    lib[tradingview-screener PyPI pkg]:::gone -. removed .-> adapter
    classDef gone stroke-dasharray: 4 4,color:#888
```

## Implementation phases

### Phase 1 — In-house payload builder, parity-pinned
- **Owner skill:** dev
- **What:** Capture golden payloads from the still-installed library, implement the in-house builder, and switch the adapter to it.
- **Files touched:** `src/market_analyser/data/adapters/_tradingview_scan.py` (new), `src/market_analyser/data/adapters/tradingview_screener.py` (imports + `query()` body + module docstring — drop the "library tracks upstream for us" sentence), `tests/data/fixtures/tradingview_scan_payloads.json` (new golden), `tests/data/test_tradingview_scan_payload.py` (new).
- **Capture step (do this first, before touching `pyproject.toml` further):** the library is still in `.venv` but `uv run` currently fails to resolve, so run the capture with `.venv/bin/python -I` from a scratch directory. Capture `(url, payload)` for at least: no filters (america); no filters (crypto); one condition per operator (all six); scalar-equality shorthand; `exchange=` appended after filters; a filter field outside `_BASE_COLUMNS` (column appended); `limit` at 1 and 500; each supported market (america, crypto, forex, egypt). Commit the fixture; record the library version (3.2.0) in its header field.
- **Done when:**
  - For every captured case, `build_scan_request(...)` returns a URL equal to the captured URL and a payload whose `json.dumps(..., sort_keys=False)` is **string-identical** to the captured one (key order matters — it feeds the cache key and must not churn).
  - The adapter's existing offline tests (`tests/data/test_tradingview_screener_adapter.py`, `test_source_contracts.py`, `test_provider_protocol.py`, `tests/integration/test_screener_end_to_end.py`) pass unchanged.
  - `grep -rn "tradingview_screener\.\(query\|column\)\|from tradingview_screener" src tests` returns nothing.
  - The builder is pure (no I/O, no module-level mutable state; returns fresh dicts — a test mutates one result and asserts a second call is unaffected).

### Phase 2 — Drop the dependency + CVE relock
- **Owner skill:** dev
- **What:** Remove `tradingview-screener==3.2.0` from `pyproject.toml`, finish the CVE-driven cutoff bump already staged in the working tree, relock, and get the full pre-push gate green.
- **Files touched:** `pyproject.toml`, `uv.lock`.
- **Steps:** the working tree already has `exclude-newer = "2026-11-22"` (today − 14 d, ADR-0012) and `mcp==1.30.0` (smallest fix release; 2.x is a major and out of scope). Rewrite the `[tool.uv]` comment to name this batch. Then `uv lock --upgrade-package mcp --upgrade-package anyio --upgrade-package certifi --upgrade-package filelock --upgrade-package msgpack --upgrade-package pyjwt --upgrade-package urllib3 --upgrade-package virtualenv` (a bare `uv lock` keeps old resolutions — see b44b4d7). If `mcp 1.30.0` needs other bumps, take the minimum and list them in the commit.
- **Done when:**
  - `uv run pip-audit` reports no known vulnerabilities (the only skips are the local `market-analyser` package).
  - The full `.husky/pre-push` chain passes: ruff check, ruff format --check, mypy --strict, pip-audit, `pnpm --filter desktop test:all`, `pytest -m "not network"`.
  - The `uv.lock` diff moves only the packages named above, their necessary transitives, and removes `tradingview-screener` (+ any deps only it pulled in — e.g. check whether `pandas`/`requests` are still required by something else; leave them if so).
  - One commit, `fix(deps): …` (direct-dep `mcp` bump), body names every CVE/PYSEC id cleared, per the CLAUDE.md CVE-driven-bump rule.
  - MCP surface sanity: `pnpm gen:api-docs` (or `uv run python -m market_analyser.apiref`) produces no diff, or the diff is explained by the mcp bump and committed alongside.

### Phase 3 — Live smoke + push
- **Owner skill:** human
- **What:** Confirm the real scanner endpoint still accepts our payload, then push.
- **Done when:** `uv run pytest -m network tests/data/test_tradingview_screener_live.py` passes, and a `screen` call from Claude Code (e.g. `{"RSI": {"lt": 30}}`, market america, limit 10) returns ≥ 1 row with the base columns populated. Then the user pushes `main` (the stuck `ae170bb` plus phases 1–2) and pre-push passes.

## Data shapes

```python
# illustrative — final names are dev's call
def build_scan_request(
    *, columns: Sequence[str], market: str,
    conditions: Sequence[tuple[str, str, Any]],  # (field, tv_operation, right)
    limit: int,
) -> tuple[str, dict[str, Any]]:
    url = f"https://scanner.tradingview.com/{market}/scan"
    payload = {"markets": [market], "symbols": {}, "options": {"lang": "en"},
               "columns": list(columns),
               "filter": [{"left": f, "operation": op, "right": v} for f, op, v in conditions]
                         or [{"left": "is_primary", "operation": "equal", "right": True}],
               "filter2": _default_filter2(), "sort": {...}, "range": [0, limit],
               "ignore_unknown_fields": False}
    return url, payload
```

## Risks & open questions

- **We lose upstream's tracking of scanner-endpoint changes.** The library's maintainers used to absorb TradingView wire changes; now we discover them via the live test. Mitigation: the `network`-marked live test exists; ADR-0009 already accepted this trade.
- **Parity preserves a possible latent quirk.** The library's default `filter2` restricts to stock/DR/fund types for *every* market, including crypto/forex. If crypto screens have been returning empty, that pre-dates this plan. Phase 1 deliberately keeps parity (no behavior change in a dependency-removal commit); phase 3's smoke should include one `market="crypto"` call, and an empty result becomes a followup bug, not scope creep here.
- **mcp 1.28.1 → 1.30.0 is a minor bump of the MCP server library.** Could shift tool-schema output; the apiref regeneration in phase 2 is the tripwire.
- **Capture must happen before the venv is re-synced.** Once phase 2 relocks and syncs, the library leaves `.venv` and the golden can no longer be produced. Phase order enforces this.

## What this plan does NOT do

- Change the filter DSL, supported fields/markets, or response parsing.
- Fix the crypto/forex `filter2` quirk (see risks — followup if confirmed).
- Upgrade `mcp` to 2.x.
- Rename the adapter module or its `source_name="tradingview-screener"` HTTP-client label (it names the data source, not the package).

## Followups (after this lands)

- If the phase-3 crypto smoke returns empty: plan a market-aware `filter2` (stock types for equity markets only).
- Restore the weekly `exclude-newer` cadence — it drifted 107 days this time and 63 days last time; consider a reminder or a scheduled chore.

## Close review (2026-12-06)

- **Verdict:** clean — no blockers. Phases 1–2 match the plan; 29 parity/adapter/integration tests pass; no residual `tradingview_screener` imports; `pandas`/`requests` correctly retained (still required by `statsmodels`, `vadersentiment`, `pip-audit`).
- **Phase 3:** `pytest -m network tests/data/test_tradingview_screener_live.py` passes; adapter screen `{"RSI": {"lt": 30}}`, america, limit 10 → 10 rows, base columns populated (run via the adapter; the MCP server was down that session). `main` already pushed at `383dc38`.
- **Plan erratum (phase 1 done-when):** the plan required builder-dict key order to be string-identical, claiming it feeds the cache key. It does not — both the wire body (`data/_http.py`, `sort_keys=True`) and the adapter's cache key sort keys, so dict order is unobservable. The implementation pinned the actual wire body instead, which is the correct invariant.
- **Confirmed pre-existing bug:** a `market="crypto"` screen with no filters returns **0 rows**. The parity-kept default `filter2` restricts to stock/DR/fund types for every market. Not a regression; routed to a followup plan (market-aware `filter2`), which must deliberately re-capture the crypto/forex golden cases.
- **Nits (not blocking):** `TV_OPERATIONS` is a public mutable dict aliased as the adapter's `_OPS` (a `MappingProxyType` would make it read-only); the `383dc38` body omits the new Python ≥ 3.15 `anyio 4.16.0` lock fork (harmless, within cutoff).
- **Living specs:** `specs/data-provider.md` unaffected (no behavioral change) — `Reconciled-through:` intentionally not bumped.
