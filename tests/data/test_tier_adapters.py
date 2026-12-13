"""Plan 0118 phase 4: the exchange tier-table adapters.

`BinanceLeverageBracketsAdapter` (signed `/fapi/v1/leverageBracket`) and
`BybitRiskLimitsAdapter` (public `/v5/market/risk-limit`), driven through a fake
HTTP client that records each request; no network.

Signing: Binance's API docs ("SIGNED Endpoint Examples") give the HMAC-SHA256
vector below. The adapter signs its own fixed query (symbol, recvWindow,
timestamp), so it cannot carry the documented query; the vector pins the recipe
(hex HMAC-SHA256 of the raw query string, keyed by the secret) and the adapter's
request URL is checked against that same recipe over the query it sent.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, cast
from urllib.parse import parse_qsl, urlsplit

import pytest

from market_analyser.data._http import HttpResponse, ResilientHttpClient, ResilientHttpError
from market_analyser.data.adapters.binance_leverage_brackets import (
    BinanceLeverageBracketsAdapter,
    TierTableError,
)
from market_analyser.data.adapters.bybit_risk_limits import BybitRiskLimitsAdapter
from market_analyser.data.types import MarginTier

DOC_SECRET = "NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j"
DOC_QUERY = (
    "symbol=LTCBTC&side=BUY&type=LIMIT&timeInForce=GTC&quantity=1&price=0.1"
    "&recvWindow=5000&timestamp=1499827319559"
)
DOC_SIGNATURE = "c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71"
API_KEY = "read-key"
TIMESTAMP_MS = 1_499_827_319_559


class _FakeHttp:
    """Records `get` calls and answers each with the queued payload (or error)."""

    def __init__(self, *payloads: Any) -> None:
        self._payloads = list(payloads)
        self.requests: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> HttpResponse:
        self.requests.append({"url": url, **kwargs})
        payload = self._payloads.pop(0) if len(self._payloads) > 1 else self._payloads[0]
        if isinstance(payload, Exception):
            raise payload
        return HttpResponse(
            status_code=200, headers={}, body=json.dumps(payload).encode(), elapsed_seconds=0.0
        )


def _http_error() -> ResilientHttpError:
    return ResilientHttpError(
        source_name="test", last_response=None, last_exception=None, attempts=3
    )


# --- Binance ----------------------------------------------------------------------

BRACKETS = [
    # Deliberately out of order: the adapter sorts by notionalFloor.
    {
        "bracket": 2,
        "initialLeverage": 100,
        "notionalCap": 500000,
        "notionalFloor": 50000,
        "maintMarginRatio": 0.005,
        "cum": 50.0,
    },
    {
        "bracket": 1,
        "initialLeverage": 125,
        "notionalCap": 50000,
        "notionalFloor": 0,
        "maintMarginRatio": 0.004,
        "cum": 0.0,
    },
    {
        "bracket": 3,
        "initialLeverage": 50,
        "notionalCap": 8000000,
        "notionalFloor": 500000,
        "maintMarginRatio": 0.01,
        "cum": 2550.0,
    },
]
EXPECTED_BINANCE = (
    MarginTier(notional_floor=0.0, mmr=0.004, maintenance_amount=0.0),
    MarginTier(notional_floor=50_000.0, mmr=0.005, maintenance_amount=50.0),
    MarginTier(notional_floor=500_000.0, mmr=0.01, maintenance_amount=2_550.0),
)


def _binance(
    http: _FakeHttp, *, creds: tuple[str, str] | None = (API_KEY, DOC_SECRET), clock: list[float]
) -> BinanceLeverageBracketsAdapter:
    return BinanceLeverageBracketsAdapter(
        lambda: creds,
        cast(ResilientHttpClient, http),
        wall_clock_ms=lambda: TIMESTAMP_MS,
        monotonic=lambda: clock[0],
    )


class TestBinance:
    def test_parses_list_shape(self) -> None:
        http = _FakeHttp(
            [{"symbol": "ETHUSDT", "brackets": []}, {"symbol": "BTCUSDT", "brackets": BRACKETS}]
        )
        assert _binance(http, clock=[0.0]).tiers("BTCUSDT") == EXPECTED_BINANCE

    def test_parses_bare_object_shape(self) -> None:
        http = _FakeHttp({"symbol": "BTCUSDT", "brackets": BRACKETS})
        assert _binance(http, clock=[0.0]).tiers("BTCUSDT") == EXPECTED_BINANCE

    def test_documented_signature_vector(self) -> None:
        digest = hmac.new(DOC_SECRET.encode(), DOC_QUERY.encode(), hashlib.sha256).hexdigest()
        assert digest == DOC_SIGNATURE

    def test_request_is_signed(self) -> None:
        http = _FakeHttp({"symbol": "BTCUSDT", "brackets": BRACKETS})
        _binance(http, clock=[0.0]).tiers("BTCUSDT")

        [request] = http.requests
        assert request["headers"] == {"X-MBX-APIKEY": API_KEY}
        parts = urlsplit(request["url"])
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
            "https://fapi.binance.com/fapi/v1/leverageBracket"
        )
        query, _, signature = parts.query.partition("&signature=")
        assert query == "symbol=BTCUSDT&recvWindow=10000&timestamp=1499827319559"
        expected = hmac.new(DOC_SECRET.encode(), query.encode(), hashlib.sha256).hexdigest()
        assert signature == expected
        assert dict(parse_qsl(parts.query))["signature"] == expected

    def test_no_credentials_returns_none_without_request(self) -> None:
        http = _FakeHttp({"symbol": "BTCUSDT", "brackets": BRACKETS})
        adapter = _binance(http, creds=None, clock=[0.0])
        assert adapter.available() is False
        assert adapter.tiers("BTCUSDT") is None
        assert http.requests == []

    def test_cached_for_a_day(self) -> None:
        clock = [1_000.0]
        http = _FakeHttp({"symbol": "BTCUSDT", "brackets": BRACKETS})
        adapter = _binance(http, clock=clock)
        adapter.tiers("BTCUSDT")
        clock[0] = 1_000.0 + 86_399.0
        assert adapter.tiers("BTCUSDT") == EXPECTED_BINANCE
        assert len(http.requests) == 1
        clock[0] = 1_000.0 + 86_400.0
        adapter.tiers("BTCUSDT")
        assert len(http.requests) == 2

    @pytest.mark.parametrize(
        "payload",
        [
            [{"symbol": "ETHUSDT", "brackets": BRACKETS}],  # symbol absent
            {"symbol": "BTCUSDT"},  # no brackets
            {"symbol": "BTCUSDT", "brackets": [{"notionalFloor": 0}]},  # missing keys
            {"symbol": "BTCUSDT", "brackets": BRACKETS[:1]},  # no floor-0 tier
        ],
    )
    def test_malformed_payload_raises(self, payload: Any) -> None:
        with pytest.raises(TierTableError, match="binance leverage brackets for BTCUSDT"):
            _binance(_FakeHttp(payload), clock=[0.0]).tiers("BTCUSDT")

    def test_http_failure_raises(self) -> None:
        with pytest.raises(TierTableError, match="binance leverage brackets for BTCUSDT"):
            _binance(_FakeHttp(_http_error()), clock=[0.0]).tiers("BTCUSDT")


# --- Bybit ------------------------------------------------------------------------


def _row(cap: str, mmr: str, deduction: str | None = "", symbol: str = "BTCUSDT") -> dict[str, Any]:
    row: dict[str, Any] = {
        "symbol": symbol,
        "riskLimitValue": cap,
        "maintenanceMargin": mmr,
        "initialMargin": "0.01",
    }
    if deduction is not None:
        row["mmDeduction"] = deduction
    return row


def _bybit_payload(rows: list[dict[str, Any]], ret_code: int = 0) -> dict[str, Any]:
    return {"retCode": ret_code, "retMsg": "OK", "result": {"category": "linear", "list": rows}}


def _bybit(http: _FakeHttp, clock: list[float]) -> BybitRiskLimitsAdapter:
    return BybitRiskLimitsAdapter(cast(ResilientHttpClient, http), monotonic=lambda: clock[0])


class TestBybit:
    def test_derived_mm_deduction(self) -> None:
        # Floors are the previous tier's cap; blank / absent deductions are derived:
        # 0; 2,000,000 x (0.01 - 0.005) = 10,000; 10,000 + 4,000,000 x 0.005 = 30,000.
        http = _FakeHttp(
            _bybit_payload(
                [
                    _row("6000000", "0.015", None),
                    _row("2000000", "0.005"),
                    _row("4000000", "0.01"),
                    _row("1000000", "0.02", symbol="ETHUSDT"),  # other symbol ignored
                ]
            )
        )
        tiers = _bybit(http, [0.0]).tiers("BTCUSDT")
        assert [(t.notional_floor, t.mmr) for t in tiers] == [
            (0.0, 0.005),
            (2_000_000.0, 0.01),
            (4_000_000.0, 0.015),
        ]
        assert [t.maintenance_amount for t in tiers] == pytest.approx(
            [0.0, 10_000.0, 30_000.0], rel=1e-12
        )
        [request] = http.requests
        assert request["url"] == "https://api.bybit.com/v5/market/risk-limit"
        assert request["params"] == {"category": "linear", "symbol": "BTCUSDT"}

    def test_stated_mm_deduction_wins(self) -> None:
        http = _FakeHttp(
            _bybit_payload([_row("2000000", "0.005", "0"), _row("4000000", "0.01", "12345")])
        )
        tiers = _bybit(http, [0.0]).tiers("BTCUSDT")
        assert [t.maintenance_amount for t in tiers] == [0.0, 12_345.0]

    def test_non_zero_ret_code_raises(self) -> None:
        http = _FakeHttp(_bybit_payload([_row("2000000", "0.005")], ret_code=10001))
        with pytest.raises(TierTableError, match="non-zero retCode"):
            _bybit(http, [0.0]).tiers("BTCUSDT")

    @pytest.mark.parametrize(
        ("payload", "message"),
        [
            (_bybit_payload([]), "empty list"),
            (_bybit_payload([_row("1000000", "0.02", symbol="ETHUSDT")]), "no rows for the symbol"),
            (_bybit_payload([_row("abc", "0.005")]), "bybit risk limits for BTCUSDT"),
        ],
    )
    def test_malformed_payload_raises(self, payload: Any, message: str) -> None:
        with pytest.raises(TierTableError, match=message):
            _bybit(_FakeHttp(payload), [0.0]).tiers("BTCUSDT")

    def test_http_failure_raises(self) -> None:
        with pytest.raises(TierTableError, match="bybit risk limits for BTCUSDT"):
            _bybit(_FakeHttp(_http_error()), [0.0]).tiers("BTCUSDT")

    def test_cached_for_a_day(self) -> None:
        clock = [0.0]
        http = _FakeHttp(_bybit_payload([_row("2000000", "0.005")]))
        adapter = _bybit(http, clock)
        adapter.tiers("BTCUSDT")
        clock[0] = 86_399.0
        adapter.tiers("BTCUSDT")
        assert len(http.requests) == 1
        clock[0] = 86_400.0
        adapter.tiers("BTCUSDT")
        assert len(http.requests) == 2
