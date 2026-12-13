"""Position intake consistency check (Plan 0118 phase 3).

When a position arrives with exchange-reported figures (usually read from a
screenshot), recompute them from side, entry, size and leverage and flag any that
disagree beyond tolerance. The check never corrects a field: a misread digit is
for the owner to confirm, and the agent echoes the parsed position back first.

Tolerances are relative. Notional is exact arithmetic, so its band only absorbs
rounding on the exchange display; margin and liquidation also absorb fees and the
bundled tier table being a snapshot.
"""

from __future__ import annotations

from typing import Literal

from market_analyser.advisor.liquidation import bundled_tiers, isolated_liquidation_price
from market_analyser.advisor.models import ConsistencyWarning, PositionInput

NOTIONAL_TOLERANCE = 0.005
MARGIN_TOLERANCE = 0.01
LIQUIDATION_TOLERANCE = 0.01

_Field = Literal["notional", "margin", "liquidation"]


def implied_liquidation(position: PositionInput) -> float | None:
    """The sidecar's isolated liquidation estimate from the bundled tiers, or `None`
    for spot and cross-margin positions (no per-position liquidation price)."""

    if position.venue == "spot" or position.margin_mode == "cross":
        return None
    return isolated_liquidation_price(
        venue=position.venue,
        side=position.side,
        entry=position.entry,
        size=position.size,
        leverage=position.leverage,
        tiers=bundled_tiers(position.venue, position.symbol),
    )


def consistency_warnings(position: PositionInput) -> list[ConsistencyWarning]:
    """One warning per reported figure that disagrees beyond its tolerance, in the
    fixed order notional, margin, liquidation."""

    reported = position.reported
    if reported is None:
        return []
    notional = position.entry * position.size
    checks: list[tuple[_Field, float | None, float | None, float]] = [
        ("notional", reported.notional, notional, NOTIONAL_TOLERANCE),
        (
            "margin",
            reported.margin,
            notional / position.leverage if position.venue != "spot" else None,
            MARGIN_TOLERANCE,
        ),
        ("liquidation", reported.liquidation, implied_liquidation(position), LIQUIDATION_TOLERANCE),
    ]
    warnings: list[ConsistencyWarning] = []
    for field, got, computed, tolerance in checks:
        if got is None or computed is None or computed <= 0:
            continue
        diff = abs(got - computed) / computed
        if diff > tolerance:
            warnings.append(
                ConsistencyWarning(
                    field=field,
                    reported=got,
                    computed=computed,
                    relative_diff=diff,
                    tolerance=tolerance,
                    message=(
                        f"reported {field} {got:,.2f} differs from {computed:,.2f} "
                        f"computed from entry {position.entry:,} x size {position.size:,}"
                        f"{f' at {position.leverage:g}x' if field != 'notional' else ''} "
                        f"by {diff:.2%}; check the extracted entry, size and leverage"
                    ),
                )
            )
    return warnings


__all__ = [
    "LIQUIDATION_TOLERANCE",
    "MARGIN_TOLERANCE",
    "NOTIONAL_TOLERANCE",
    "consistency_warnings",
    "implied_liquidation",
]
