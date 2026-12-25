"""How an order moves from placed to delivered, and when.

    placed -> accepted -> preparing -> out_for_delivery -> delivered
    placed, accepted or preparing -> cancelled

Each order stores when its next step is due. That time decides, not the moment at which the
simulator gets to it, so an order that waited through a restart ends up with the same times.
Callers commit.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Order, OrderStatus
from app.refusals import Code, RefusedError

NEXT_STATUS = {
    OrderStatus.PLACED: OrderStatus.ACCEPTED,
    OrderStatus.ACCEPTED: OrderStatus.PREPARING,
    OrderStatus.PREPARING: OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.OUT_FOR_DELIVERY: OrderStatus.DELIVERED,
}
CANCELLABLE = frozenset({OrderStatus.PLACED, OrderStatus.ACCEPTED, OrderStatus.PREPARING})


@dataclass(frozen=True)
class Simulation:
    """Whether orders move on by themselves, and how long each step takes to be reached."""

    is_enabled: bool
    delays: Mapping[OrderStatus, timedelta]

    def delay_after(self, status: OrderStatus) -> timedelta | None:
        """Return the wait before the next step, or None if there is no next step."""
        following = NEXT_STATUS.get(status)
        return None if following is None else self.delays[following]


def advance_due_orders(session: Session, simulation: Simulation, limit: int = 100) -> int:
    """Move on up to this many orders whose next step is due. Return how many there were."""
    now = current_time(session)
    orders = session.scalars(
        select(Order)
        .where(Order.next_step_at <= now)
        .order_by(Order.next_step_at)
        .limit(limit)
        # Leave out orders that a cancellation or another server is working on.
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    for order in orders:
        _catch_up(session, order, now, simulation)
    return len(orders)


def cancel(session: Session, order: Order, simulation: Simulation) -> None:
    """Cancel an order that the caller has locked. Repeating it changes nothing."""
    # The time now, and not when the transaction started, because the lock may have waited.
    now = current_time(session)
    if simulation.is_enabled:
        # The simulator may be late. Food that should have left by now cannot be cancelled.
        _catch_up(session, order, now, simulation)
    if order.status is OrderStatus.CANCELLED:
        return
    if order.status not in CANCELLABLE:
        description = order.status.value.replace("_", " ")
        raise RefusedError(
            Code.ORDER_NOT_CANCELLABLE, f"The order is already {description}, so it is too late"
        )
    order.status = OrderStatus.CANCELLED
    order.cancelled_at = now
    order.next_step_at = None
    session.flush()


def current_time(session: Session) -> datetime:
    return session.scalars(select(func.clock_timestamp())).one()


def _catch_up(session: Session, order: Order, now: datetime, simulation: Simulation) -> None:
    """Take every step that is due, and record when it was due rather than the time now."""
    while order.next_step_at is not None and order.next_step_at <= now:
        due_at = order.next_step_at
        order.status = NEXT_STATUS[order.status]
        setattr(order, f"{order.status.value}_at", due_at)
        delay = simulation.delay_after(order.status)
        order.next_step_at = None if delay is None else due_at + delay
        session.flush()  # One step at a time, because the database rejects skipped steps.
