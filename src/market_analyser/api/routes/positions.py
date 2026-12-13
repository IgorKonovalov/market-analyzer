"""Renderer-facing positions routes (Plan 0118 phase 3).

The viewer's Positions surface reads what the agent stores through the `positions`
MCP tool:

- ``GET /positions?status=open|closed|all`` — the position list;
- ``GET /positions/{position_id}`` — one position;
- ``GET /positions/{position_id}/risk`` — the `position_risk` arithmetic for one
  stored position, without publishing chart annotations (the viewer draws its own
  overlay from this payload);
- ``GET /account`` — account equity and default risk percent.

Read-only: writes stay on the MCP side, the "agent creates" grain of ADR-0015.
Renderer-bearer-gated by the central middleware in `app.py`; registered only when
persistence is wired.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from market_analyser.advisor.models import AccountSettings, Position, PositionRisk
from market_analyser.api.mcp_tools.position_risk import (
    PositionRiskInput,
    position_risk_response,
)
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionsRepository,
)

router = APIRouter()


def _positions(request: Request) -> PositionsRepository:
    repo: PositionsRepository | None = request.app.state.positions_repository
    if repo is None:
        raise HTTPException(status_code=503, detail="positions persistence not configured")
    return repo


@router.get("/positions", response_model=list[Position])
def list_positions(
    request: Request,
    status: Literal["open", "closed", "all"] = Query(default="open"),
) -> list[Position]:
    return _positions(request).list(status=None if status == "all" else status)


@router.get("/positions/{position_id}", response_model=Position)
def get_position(request: Request, position_id: int) -> Position:
    found = _positions(request).get(position_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no position with id {position_id}")
    return found


@router.get("/positions/{position_id}/risk", response_model=PositionRisk)
def get_position_risk(request: Request, position_id: int) -> PositionRisk:
    positions = _positions(request)
    if positions.get(position_id) is None:
        raise HTTPException(status_code=404, detail=f"no position with id {position_id}")
    state = request.app.state
    risk, _ = position_risk_response(
        PositionRiskInput(position_id=position_id, publish=False),
        provider=state.provider,
        positions_repository=positions,
        account_repository=state.account_repository,
        metric_points_repository=state.metric_points_repository,
        tier_sources=state.position_tier_sources,
        now=datetime.now(tz=UTC),
        bars_memo=state.position_bars_memo,
    )
    return risk


@router.get("/account", response_model=AccountSettings)
def get_account(request: Request) -> AccountSettings:
    repo: AccountSettingsRepository | None = request.app.state.account_repository
    if repo is None:
        raise HTTPException(status_code=503, detail="positions persistence not configured")
    return repo.get()
