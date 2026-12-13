"""Repositories for `positions` + `account_settings` (Plan 0118 phase 3).

Positions cross the storage boundary as validated `advisor.models` types in both
directions: writes take a `PositionInput` (already validated), reads rebuild a
`Position` so a corrupted row fails loudly. Wall-clock stays out: `now` is injected
by the caller (the tool or route owns the clock read).

Reads are ordered deterministically: open positions first, then by `opened_at`
descending, `id` descending as the tiebreak.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import TypeAdapter
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from market_analyser.advisor.models import (
    AccountSettings,
    Position,
    PositionInput,
    ReportedFigures,
    StopRule,
)
from market_analyser.persistence.models.positions import AccountSettingsRow, PositionRow

_STOP_RULE: TypeAdapter[StopRule] = TypeAdapter(StopRule)
_ACCOUNT_ROW_ID = 1


class PositionNotFoundError(LookupError):
    """No position with the given id."""


class PositionsRepository:
    """CRUD facade for the `positions` table. Owns its own per-call sessions."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    def upsert(self, position: PositionInput, *, now: datetime) -> Position:
        """Insert `position` (no `id`) or replace the stored fields of `position.id`.
        An update keeps the stored status, `closed_at` and `exit_price`, and keeps the
        stored `opened_at` unless the input supplies one."""

        _require_utc(now)
        with self._session_factory() as session, session.begin():
            if position.id is None:
                row = PositionRow(status="open", closed_at=None, exit_price=None)
                session.add(row)
                opened_at = position.opened_at or now
            else:
                existing = session.get(PositionRow, position.id)
                if existing is None:
                    raise PositionNotFoundError(f"no position with id {position.id}")
                row = existing
                opened_at = position.opened_at or _utc(row.opened_at)
            _fill(row, position, opened_at=opened_at, now=now)
            session.flush()
            return _row_to_position(row)

    def get(self, position_id: int) -> Position | None:
        with self._session_factory() as session:
            row = session.get(PositionRow, position_id)
            return _row_to_position(row) if row is not None else None

    def list(self, *, status: str | None = "open") -> list[Position]:
        """Positions with `status` ("open" / "closed"), or all when `None`."""

        stmt = select(PositionRow).order_by(
            case((PositionRow.status == "open", 0), else_=1),
            PositionRow.opened_at.desc(),
            PositionRow.id.desc(),
        )
        if status is not None:
            stmt = stmt.where(PositionRow.status == status)
        with self._session_factory() as session:
            return [_row_to_position(row) for row in session.scalars(stmt)]

    def close(self, position_id: int, *, now: datetime, exit_price: float | None) -> Position:
        """Mark a position closed at `now`, recording the exit price if given."""

        _require_utc(now)
        if exit_price is not None and exit_price <= 0:
            raise ValueError(f"exit_price must be > 0, got {exit_price}")
        with self._session_factory() as session, session.begin():
            row = session.get(PositionRow, position_id)
            if row is None:
                raise PositionNotFoundError(f"no position with id {position_id}")
            row.status = "closed"
            row.closed_at = now
            row.exit_price = exit_price
            row.updated_at = now
            session.flush()
            return _row_to_position(row)


class AccountSettingsRepository:
    """Read and write the single account-settings row."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    def get(self) -> AccountSettings:
        with self._session_factory() as session:
            row = session.get(AccountSettingsRow, _ACCOUNT_ROW_ID)
            if row is None:
                return AccountSettings()
            return AccountSettings(
                account_equity=row.account_equity,
                risk_pct=row.risk_pct,
                updated_at=_utc(row.updated_at),
            )

    def set(self, settings: AccountSettings, *, now: datetime) -> AccountSettings:
        """Replace both fields (a `None` clears one)."""

        _require_utc(now)
        with self._session_factory() as session, session.begin():
            row = session.get(AccountSettingsRow, _ACCOUNT_ROW_ID)
            if row is None:
                row = AccountSettingsRow(id=_ACCOUNT_ROW_ID)
                session.add(row)
            row.account_equity = settings.account_equity
            row.risk_pct = settings.risk_pct
            row.updated_at = now
        return AccountSettings(
            account_equity=settings.account_equity, risk_pct=settings.risk_pct, updated_at=now
        )


def _fill(row: PositionRow, position: PositionInput, *, opened_at: datetime, now: datetime) -> None:
    row.symbol = position.symbol
    row.venue = position.venue
    row.side = position.side
    row.entry = position.entry
    row.size = position.size
    row.leverage = position.leverage
    row.margin_mode = position.margin_mode
    row.timeframe = position.timeframe
    row.account_equity = position.account_equity
    row.risk_pct = position.risk_pct
    row.invalidation = position.invalidation
    row.stop = position.stop
    row.stop_rule = position.stop_rule.model_dump_json()
    row.targets = json.dumps(position.targets)
    row.thesis = position.thesis
    row.source = position.source
    row.reported = position.reported.model_dump_json() if position.reported else None
    row.opened_at = opened_at
    row.updated_at = now


def _row_to_position(row: PositionRow) -> Position:
    """Rebuild through `model_validate` so the stored strings are re-checked against
    the `Position` literals and geometry rules."""

    return Position.model_validate(
        {
            "id": row.id,
            "symbol": row.symbol,
            "venue": row.venue,
            "side": row.side,
            "entry": row.entry,
            "size": row.size,
            "leverage": row.leverage,
            "margin_mode": row.margin_mode,
            "timeframe": row.timeframe,
            "account_equity": row.account_equity,
            "risk_pct": row.risk_pct,
            "invalidation": row.invalidation,
            "stop": row.stop,
            "stop_rule": _STOP_RULE.validate_json(row.stop_rule),
            "targets": json.loads(row.targets),
            "thesis": row.thesis,
            "source": row.source,
            "reported": (
                ReportedFigures.model_validate_json(row.reported) if row.reported else None
            ),
            "status": row.status,
            "opened_at": _utc(row.opened_at),
            "closed_at": _utc(row.closed_at) if row.closed_at is not None else None,
            "exit_price": row.exit_price,
            "updated_at": _utc(row.updated_at),
        }
    )


def _utc(value: datetime) -> datetime:
    """SQLite drops tzinfo on read; stored values are UTC by construction."""

    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _require_utc(now: datetime) -> None:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (UTC)")


__all__ = [
    "AccountSettingsRepository",
    "PositionNotFoundError",
    "PositionsRepository",
]
