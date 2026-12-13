"""Plan 0118 phases 3 and 6: the renderer-facing positions routes.

`GET /positions`, `GET /positions/{id}`, `GET /positions/{id}/risk` (404 for an
unknown id) and `GET /account`, behind the renderer bearer. The risk route reads
bars from a stub provider serving the BTCUSDT 1d fixture; no network.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from market_analyser.advisor.models import AccountSettings, PositionInput
from market_analyser.api.app import create_app
from market_analyser.data.types import Bar
from market_analyser.persistence.engine import make_engine, make_session_factory
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionsRepository,
)

RENDERER_SECRET = "renderer-test-secret"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "btcusdt_1d.json"
DAILY = [Bar(**row) for row in json.loads(FIXTURE.read_text())]
T0 = datetime(2026, 3, 1, tzinfo=UTC)
T1 = datetime(2026, 4, 1, tzinfo=UTC)


class _FixtureProvider:
    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        return DAILY if timeframe == "1d" else []


@pytest.fixture
def engine() -> Iterator[Engine]:
    engine = make_engine(":memory:")
    yield engine
    engine.dispose()


@pytest.fixture
def client(engine: Engine) -> TestClient:
    app = create_app(
        secret=RENDERER_SECRET,
        provider=_FixtureProvider(),  # type: ignore[arg-type]  # serves the fixture only
        engine=engine,
    )
    return TestClient(app)


@pytest.fixture
def positions(engine: Engine, client: TestClient) -> PositionsRepository:
    # `client` first: create_app applied the migrations on this engine.
    return PositionsRepository(make_session_factory(engine))


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {RENDERER_SECRET}"}


def _long(**overrides: Any) -> PositionInput:
    fields: dict[str, Any] = {
        "symbol": "BTCUSDT",
        "venue": "binance_usdm",
        "side": "long",
        "entry": 72_000.0,
        "size": 0.1,
        "leverage": 10.0,
        "timeframe": "1d",
        "targets": [80_000.0],
    }
    fields.update(overrides)
    return PositionInput.model_validate(fields)


def test_routes_require_the_bearer(client: TestClient) -> None:
    for path in ("/positions", "/positions/1", "/positions/1/risk", "/account"):
        assert client.get(path).status_code == 401


def test_list_positions(client: TestClient, positions: PositionsRepository) -> None:
    older = positions.upsert(_long(opened_at=T0), now=T1)
    newer = positions.upsert(_long(opened_at=T1), now=T1)
    closed = positions.upsert(_long(opened_at=T1), now=T1)
    positions.close(closed.id, now=T1, exit_price=70_000.0)

    response = client.get("/positions", headers=_auth())
    assert response.status_code == 200
    assert [p["id"] for p in response.json()] == [newer.id, older.id]
    assert response.json()[0] == newer.model_dump(mode="json")

    closed_ids = [p["id"] for p in client.get("/positions?status=closed", headers=_auth()).json()]
    assert closed_ids == [closed.id]
    all_ids = [p["id"] for p in client.get("/positions?status=all", headers=_auth()).json()]
    assert all_ids == [newer.id, older.id, closed.id]
    assert client.get("/positions?status=bogus", headers=_auth()).status_code == 422


def test_get_position(client: TestClient, positions: PositionsRepository) -> None:
    stored = positions.upsert(_long(opened_at=T0), now=T1)
    response = client.get(f"/positions/{stored.id}", headers=_auth())
    assert response.status_code == 200
    assert response.json() == stored.model_dump(mode="json")
    missing = client.get("/positions/999", headers=_auth())
    assert missing.status_code == 404
    assert missing.json()["detail"] == "no position with id 999"


def test_position_risk(client: TestClient, positions: PositionsRepository) -> None:
    stored = positions.upsert(_long(opened_at=T0), now=T1)
    response = client.get(f"/positions/{stored.id}/risk", headers=_auth())
    assert response.status_code == 200
    body = response.json()
    assert body["position_id"] == stored.id
    assert body["as_of"] == "2026-06-13T00:00:00Z"
    assert body["mark"] == 64_186.49
    assert body["invalidation"] == 70_983.0
    assert body["htf_timeframe"] is None  # the stub serves no 1w bars
    # Binance tier 0: LP = (720 - 7,200) / (0.1 x 0.004 - 0.1).
    assert body["liquidation"]["price"] == pytest.approx(6_480.0 / 0.0996, rel=1e-12)
    assert body["notes"] == ["no Binance read key: bundled tier table, liquidation is an estimate"]
    missing = client.get("/positions/999/risk", headers=_auth())
    assert missing.status_code == 404
    assert missing.json()["detail"] == "no position with id 999"


def test_account(client: TestClient, engine: Engine) -> None:
    empty = client.get("/account", headers=_auth())
    assert empty.status_code == 200
    assert empty.json() == {"account_equity": None, "risk_pct": None, "updated_at": None}

    AccountSettingsRepository(make_session_factory(engine)).set(
        AccountSettings(account_equity=20_000.0, risk_pct=0.75), now=T1
    )
    assert client.get("/account", headers=_auth()).json() == {
        "account_equity": 20_000.0,
        "risk_pct": 0.75,
        "updated_at": "2026-04-01T00:00:00Z",
    }
