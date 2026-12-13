"""Plan 0119 phase 6: `analysis/squeeze.py` golden tests.

Geometry (the digest's squeeze example: wide bands after a volatile move,
then the tightest band-width in months): 200 bars alternating 100 / 110, then
30 bars alternating 104 / 106. Any 20 alternating closes have mean 105, so the
wide band-width is 4 * 5 / 105 and the tight one 4 * 1 / 105.
"""

from __future__ import annotations

import pytest

from market_analyser.analysis.squeeze import squeeze
from tests.analysis.synthetic import bars_from_closes, ts

_WIDE = [100.0 if k % 2 == 0 else 110.0 for k in range(200)]
_TIGHT = [104.0 if k % 2 == 0 else 106.0 for k in range(30)]


def test_squeeze_on_at_the_tightest_band_width() -> None:
    read = squeeze(bars_from_closes(_WIDE + _TIGHT))

    assert read is not None
    assert read.on is True
    assert read.bbw == pytest.approx(4.0 / 105.0)
    assert read.window_low == pytest.approx(4.0 / 105.0)
    # Bars 219..229 hold a fully tight window: 11 tied lows in the last 150.
    assert read.percentile == pytest.approx(100.0 * 11 / 150)
    assert (read.last_on_index, read.last_on_ts) == (229, ts(229))


def test_squeeze_off_once_the_bands_expand() -> None:
    read = squeeze(bars_from_closes(_WIDE + _TIGHT + [120.0]))

    assert read is not None
    assert read.on is False
    assert read.last_on_index == 229


def test_undefined_band_has_no_read() -> None:
    assert squeeze(bars_from_closes([100.0] * 10)) is None
