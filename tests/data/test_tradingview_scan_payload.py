"""Plan 0116 phase 1 — the in-house TradingView scan builder is wire-identical to
the removed `tradingview-screener` 3.2.0 package.

`fixtures/tradingview_scan_payloads.json` was captured by driving the
library-backed adapter through a fake transport before the package was dropped:
each case records the exact URL and wire body the adapter POSTed. The adapter,
now on the in-house builder, must reproduce every one byte for byte.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from market_analyser.data._http import HttpResponse, ResilientHttpClient
from market_analyser.data.adapters._tradingview_scan import build_scan_request
from market_analyser.data.adapters.tradingview_screener import TradingViewScreenerAdapter

_GOLDEN = json.loads(
    (Path(__file__).parent / "fixtures" / "tradingview_scan_payloads.json").read_text("utf-8"),
)
_CASES: list[dict[str, Any]] = _GOLDEN["cases"]


def test_golden_was_captured_from_the_library() -> None:
    assert _GOLDEN["captured_from"] == "tradingview-screener==3.2.0"
    assert len(_CASES) >= 18
    markets = {case["input"]["market"] for case in _CASES}
    assert markets == {"america", "crypto", "forex", "egypt"}
    ops = {
        op
        for case in _CASES
        for spec in case["input"]["filters"].values()
        if isinstance(spec, dict)
        for op in spec
    }
    assert ops == {"lt", "lte", "gt", "gte", "eq", "ne"}


@pytest.mark.parametrize("case", _CASES, ids=lambda c: json.dumps(c["input"], sort_keys=True))
def test_adapter_request_matches_library_golden(case: dict[str, Any]) -> None:
    client = ResilientHttpClient(source_name="tv-parity")
    seen: dict[str, Any] = {}

    def fake(method: str, url: str, body: Any, headers: Any, *, proxy: Any) -> HttpResponse:
        seen.update(method=method, url=url, body=body.decode("utf-8"))
        return HttpResponse(status_code=200, headers={}, body=b'{"data":[]}', elapsed_seconds=0.0)

    client._perform_request = fake  # type: ignore[method-assign]  # transport seam
    inp = case["input"]
    TradingViewScreenerAdapter(http_client=client).query(
        inp["filters"],
        market=inp["market"],
        exchange=inp["exchange"],
        limit=inp["limit"],
    )

    assert seen["method"] == case["method"]
    assert seen["url"] == case["url"]
    assert seen["body"] == case["body"]


def test_no_conditions_sends_is_primary_default_and_conditions_replace_it() -> None:
    _, bare = build_scan_request(columns=["name"], market="america", conditions=[], limit=5)
    assert bare["filter"] == [{"left": "is_primary", "operation": "equal", "right": True}]

    _, filtered = build_scan_request(
        columns=["name"],
        market="america",
        conditions=[("RSI", "less", 30)],
        limit=5,
    )
    assert filtered["filter"] == [{"left": "RSI", "operation": "less", "right": 30}]


def test_builder_returns_independent_payloads() -> None:
    kwargs: dict[str, Any] = {"columns": ["name"], "market": "crypto", "conditions": [], "limit": 3}
    url, first = build_scan_request(**kwargs)
    first["filter"].append({"left": "x", "operation": "equal", "right": 1})
    first["filter2"]["operands"].clear()
    first["range"][1] = 999

    url2, second = build_scan_request(**kwargs)
    assert url == url2 == "https://scanner.tradingview.com/crypto/scan"
    assert second["filter"] == [{"left": "is_primary", "operation": "equal", "right": True}]
    assert len(second["filter2"]["operands"]) == 2
    assert second["range"] == [0, 3]
