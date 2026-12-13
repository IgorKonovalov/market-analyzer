"""`positions` MCP tool (Plan 0118 phase 3).

One verb over the owner's positions store and account settings, discriminated by
`action`:

- `list` — positions by status (`open` by default, `closed`, or `all`);
- `get` — one position by id;
- `upsert` — create (no `id`) or replace a position; returns the stored position
  plus `consistency_warnings` comparing any exchange-reported figures with the
  sidecar's recomputation (screenshot intake, `source="screenshot"`);
- `close` — mark a position closed, optionally with the exit price;
- `get_account` / `set_account` — the one account's equity and default risk percent.

The tool stores and checks; it never sizes, opens or closes anything on an exchange
(ADR-0029). The repository owns persistence; this module is the thin boundary.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, model_validator

from market_analyser.advisor.intake import consistency_warnings, implied_liquidation
from market_analyser.advisor.models import AccountSettings, PositionInput
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionNotFoundError,
    PositionsRepository,
)

PositionsAction = Literal["list", "get", "upsert", "close", "get_account", "set_account"]

POSITIONS_DESCRIPTION = (
    "The owner's positions store and account settings. action='list' (status: open "
    "| closed | all, default open); 'get' (position_id); 'upsert' (position: {id?, "
    "symbol, venue: binance_usdm | bybit_uta | spot, side: long | short, entry, size "
    "(base quantity), leverage, margin_mode: isolated | cross, timeframe (default 4h), "
    "account_equity?, risk_pct?, invalidation?, stop?, stop_rule? {rule: "
    "structure_minus_atr, k} | {rule: close_only} | {rule: fixed}, targets[], thesis, "
    "opened_at?, source: typed | screenshot, reported? {notional?, margin?, "
    "liquidation?}}); 'close' (position_id, exit_price?); 'get_account'; "
    "'set_account' (account_equity?, risk_pct?). Invalidation (thesis wrong) and stop "
    "(order level) are separate. For a position read from a screenshot set "
    "source='screenshot', put the exchange's own figures in `reported`, and ECHO the "
    "parsed position back to the owner before analysing it: upsert returns "
    "consistency_warnings when a reported figure disagrees with the recomputation "
    "beyond tolerance. Advisory only; nothing is sent to an exchange."
)


class PositionsInput(BaseModel):
    """Boundary model for the `positions` tool; per-action required fields are
    checked here so a malformed call fails before any read or write."""

    model_config = ConfigDict(extra="forbid")

    action: PositionsAction
    position: PositionInput | None = None
    position_id: int | None = None
    status: Literal["open", "closed", "all"] = "open"
    exit_price: float | None = Field(default=None, gt=0)
    account_equity: float | None = Field(default=None, gt=0)
    risk_pct: float | None = Field(default=None, gt=0, le=100)

    @model_validator(mode="after")
    def _required_per_action(self) -> PositionsInput:
        if self.action == "upsert" and self.position is None:
            raise ValueError("action='upsert' needs `position`")
        if self.action in ("get", "close") and self.position_id is None:
            raise ValueError(f"action={self.action!r} needs `position_id`")
        return self


def positions_response(
    params: PositionsInput,
    *,
    positions_repository: PositionsRepository,
    account_repository: AccountSettingsRepository,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Body of the tool. `now` is injectable for tests; production reads the clock."""

    resolved_now = now if now is not None else datetime.now(UTC)
    if params.action == "list":
        status = None if params.status == "all" else params.status
        listed = positions_repository.list(status=status)
        return {"positions": [p.model_dump(mode="json") for p in listed]}
    if params.action == "get":
        assert params.position_id is not None  # enforced by PositionsInput
        found = positions_repository.get(params.position_id)
        if found is None:
            raise PositionNotFoundError(f"no position with id {params.position_id}")
        return {"position": found.model_dump(mode="json")}
    if params.action == "upsert":
        assert params.position is not None  # enforced by PositionsInput
        stored = positions_repository.upsert(params.position, now=resolved_now)
        estimate = implied_liquidation(params.position)
        return {
            "position": stored.model_dump(mode="json"),
            "notional": params.position.entry * params.position.size,
            "implied_liquidation": estimate,
            "implied_liquidation_basis": "estimate (bundled tier table)"
            if estimate is not None
            else None,
            "consistency_warnings": [
                w.model_dump(mode="json") for w in consistency_warnings(params.position)
            ],
        }
    if params.action == "close":
        assert params.position_id is not None  # enforced by PositionsInput
        closed = positions_repository.close(
            params.position_id, now=resolved_now, exit_price=params.exit_price
        )
        return {"position": closed.model_dump(mode="json")}
    if params.action == "get_account":
        return {"account": account_repository.get().model_dump(mode="json")}
    settings = AccountSettings(account_equity=params.account_equity, risk_pct=params.risk_pct)
    return {"account": account_repository.set(settings, now=resolved_now).model_dump(mode="json")}


def register_positions(
    server: FastMCP,
    *,
    positions_repository: PositionsRepository,
    account_repository: AccountSettingsRepository,
) -> None:
    """Bind `positions` to `server`; the repositories are captured by closure."""

    @server.tool(description=POSITIONS_DESCRIPTION)
    async def positions(params: PositionsInput) -> dict[str, Any]:
        return await asyncio.to_thread(
            positions_response,
            params,
            positions_repository=positions_repository,
            account_repository=account_repository,
        )


__all__ = ["POSITIONS_DESCRIPTION", "PositionsInput", "positions_response", "register_positions"]
