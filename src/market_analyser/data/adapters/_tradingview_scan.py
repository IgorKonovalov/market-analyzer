"""TradingView scanner request builder — Plan 0116 (ADR-0009).

Pure construction of the ``POST https://scanner.tradingview.com/{market}/scan``
request body. Replaces the ``tradingview-screener`` package (removed from the
PyPI index 2026-12-06), which this codebase only ever used as a payload builder.
The output is wire-identical to that package's 3.2.0 ``Query`` for every shape
the adapter produces, pinned by ``tests/data/fixtures/tradingview_scan_payloads.json``.

No I/O, no module-level mutable state: every call returns freshly built dicts.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

SCAN_URL_TEMPLATE = "https://scanner.tradingview.com/{market}/scan"

# Our filter-DSL operator names -> TradingView's scanner `operation` names.
TV_OPERATIONS: dict[str, str] = {
    "lt": "less",
    "lte": "eless",
    "gt": "greater",
    "gte": "egreater",
    "eq": "equal",
    "ne": "nequal",
}

_DEFAULT_OFFSET = 0


def _expr(left: str, operation: str, right: Any) -> dict[str, Any]:
    return {"expression": {"left": left, "operation": operation, "right": right}}


def _all_of(*operands: dict[str, Any]) -> dict[str, Any]:
    return {"operation": {"operator": "and", "operands": list(operands)}}


def _default_filter2() -> dict[str, Any]:
    """The instrument-type clause the scanner UI (and the old library) sends by
    default: common/preferred stock, DRs, and non-ETF/mutual/closed-end funds,
    excluding pre-IPO. Kept for wire parity — it applies to every market,
    including crypto/forex (Plan 0116 risk: parity, not a fix)."""
    return {
        "operator": "and",
        "operands": [
            {
                "operation": {
                    "operator": "or",
                    "operands": [
                        _all_of(
                            _expr("type", "equal", "stock"),
                            _expr("typespecs", "has", ["common"]),
                        ),
                        _all_of(
                            _expr("type", "equal", "stock"),
                            _expr("typespecs", "has", ["preferred"]),
                        ),
                        _all_of(_expr("type", "equal", "dr")),
                        _all_of(
                            _expr("type", "equal", "fund"),
                            _expr("typespecs", "has_none_of", ["etf", "mutual", "closedend"]),
                        ),
                    ],
                },
            },
            _expr("typespecs", "has_none_of", ["pre-ipo"]),
        ],
    }


def build_scan_request(
    *,
    columns: Sequence[str],
    market: str,
    conditions: Sequence[tuple[str, str, Any]],
    limit: int,
) -> tuple[str, dict[str, Any]]:
    """Return ``(url, payload)`` for one scanner request.

    ``conditions`` are ``(field, tv_operation, right)`` triples, where
    ``tv_operation`` is a TradingView operation name (see ``TV_OPERATIONS``).
    With no conditions the scanner's default ``is_primary`` filter is sent;
    any condition replaces it (the old library's ``where()`` semantics).
    Callers validate inputs; this function only shapes them.
    """
    filters = [{"left": field, "operation": op, "right": right} for field, op, right in conditions]
    if not filters:
        filters = [{"left": "is_primary", "operation": "equal", "right": True}]
    payload: dict[str, Any] = {
        "markets": [market],
        "symbols": {},
        "options": {"lang": "en"},
        "columns": list(columns),
        "filter": filters,
        "filter2": _default_filter2(),
        "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
        "range": [_DEFAULT_OFFSET, limit],
        "ignore_unknown_fields": False,
    }
    return SCAN_URL_TEMPLATE.format(market=market), payload


__all__ = ["SCAN_URL_TEMPLATE", "TV_OPERATIONS", "build_scan_request"]
