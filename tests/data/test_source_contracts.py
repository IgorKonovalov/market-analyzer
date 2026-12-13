"""Plan 0028 phase 1 done-when: every concrete adapter satisfies its
per-capability source Protocol (ADR-0031).

`@runtime_checkable` `isinstance` only checks method *presence*, so each case
pairs it with an `inspect.signature` comparison that pins the method *shape* —
the "validate beyond getattr" discipline. The suite fails if an adapter drops or renames a
contract method (isinstance) or changes its parameter list (signature).

Adapters are constructed with defaults; that wires a real HTTP client but makes
no network call, so this module needs no `network` marker.
"""

from __future__ import annotations

import inspect

import pytest

from market_analyser.data.adapters.binance_klines import BinanceKlinesAdapter
from market_analyser.data.adapters.coinbase import CoinbaseAdapter
from market_analyser.data.adapters.crypto_fear_greed import CryptoFearGreedAdapter
from market_analyser.data.sources import (
    MarketSentimentSource,
    OhlcvSource,
    QuoteSource,
    SymbolSearchSource,
)

# (label, adapter, capability Protocol, the method the Protocol contracts).
# Each exchange adapter appears three times — it carries three capabilities.
_CONTRACTS = [
    ("binance/ohlcv", BinanceKlinesAdapter(), OhlcvSource, "fetch_ohlcv"),
    ("binance/search", BinanceKlinesAdapter(), SymbolSearchSource, "search"),
    ("binance/quote", BinanceKlinesAdapter(), QuoteSource, "get_quote"),
    ("coinbase/ohlcv", CoinbaseAdapter(), OhlcvSource, "fetch_ohlcv"),
    ("coinbase/search", CoinbaseAdapter(), SymbolSearchSource, "search"),
    ("coinbase/quote", CoinbaseAdapter(), QuoteSource, "get_quote"),
    ("crypto_fng", CryptoFearGreedAdapter(), MarketSentimentSource, "fetch_current"),
]


@pytest.mark.parametrize(
    ("label", "adapter", "protocol", "method"),
    _CONTRACTS,
    ids=[c[0] for c in _CONTRACTS],
)
def test_adapter_satisfies_capability(
    label: str, adapter: object, protocol: type, method: str
) -> None:
    # Presence: @runtime_checkable confirms the contract method exists.
    assert isinstance(adapter, protocol)
    # Shape: the adapter's method signature matches the Protocol's, so a renamed
    # parameter or dropped argument is caught too (isinstance alone would not).
    expected = list(inspect.signature(getattr(protocol, method)).parameters)
    actual = list(inspect.signature(getattr(type(adapter), method)).parameters)
    assert actual == expected, f"{label}: {method} signature drifted from {protocol.__name__}"


def test_runtime_checkable_detects_a_dropped_method() -> None:
    """Guard the guard: a type missing the contract method must fail isinstance,
    proving the per-adapter assertions above would catch a real drop."""

    class NotAnOhlcvSource:
        pass

    assert not isinstance(NotAnOhlcvSource(), OhlcvSource)
    assert isinstance(BinanceKlinesAdapter(), OhlcvSource)
