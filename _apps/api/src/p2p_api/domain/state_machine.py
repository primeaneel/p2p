"""Canonical Order Finite-State Machine matching docs/STATE_MACHINE.md."""

from __future__ import annotations

from p2p_api.core.exceptions import InvalidOrderStateError
from p2p_api.db.models import OrderStatus

ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.CREATED: frozenset({OrderStatus.PROCESSING, OrderStatus.EXPIRED}),
    OrderStatus.PROCESSING: frozenset(
        {
            OrderStatus.CREATED,
            OrderStatus.EXPIRED,
            OrderStatus.AWAITING_RECEIPT,
            OrderStatus.PAID,
            OrderStatus.ON_HOLD,
        }
    ),
    OrderStatus.AWAITING_RECEIPT: frozenset({OrderStatus.PAID, OrderStatus.ON_HOLD}),
    OrderStatus.ON_HOLD: frozenset({OrderStatus.PAID, OrderStatus.DISPUTE}),
    OrderStatus.PAID: frozenset({OrderStatus.DISPUTE}),
    OrderStatus.EXPIRED: frozenset({OrderStatus.DISPUTE}),
    OrderStatus.CANCELED: frozenset(),
    OrderStatus.DISPUTE: frozenset({OrderStatus.PAID, OrderStatus.CANCELED}),
}


def assert_transition_allowed(current: OrderStatus, target: OrderStatus) -> None:
    """Validate state transition against docs/STATE_MACHINE.md."""
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidOrderStateError(
            f"Transition {current.value} -> {target.value} is not allowed"
        )
