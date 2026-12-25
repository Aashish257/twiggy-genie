"""Listing, tracking and cancelling orders, and the simulator that moves them on."""

import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import ValidationError
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import Dish, Order, OrderStatus, Restaurant
from app.lifecycle import NEXT_STATUS, Simulation, advance_due_orders
from app.main import create_app
from app.simulator import OrderSimulator
from tests.support import Buyer, assert_refused, change_catalog, in_parallel

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("saved_catalog")]

STEPS = list(NEXT_STATUS.values())
# Different for every step, so that a mix-up between them is noticed.
DELAYS = dict(zip(STEPS, [timedelta(seconds=seconds) for seconds in (10, 20, 30, 40)]))
# When each step is due, counted from the time the order was placed.
DUE = dict(zip(STEPS, [timedelta(seconds=seconds) for seconds in (10, 30, 60, 100)]))
SIMULATION = Simulation(is_enabled=True, delays=DELAYS)
FAST = {
    "order_simulator_enabled": True,
    "order_simulator_interval_seconds": 0.02,
    "order_accepted_after_seconds": 0.1,
    "order_preparing_after_seconds": 0.2,
    "order_out_for_delivery_after_seconds": 0.3,
    "order_delivered_after_seconds": 0.4,
}


class Tracker(Buyer):
    def order(self) -> dict:
        """Order a plate of rice."""
        assert self.add("D9001").status_code == 200
        response = self.place(self.confirmation())
        assert response.status_code == 201, response.text
        return response.json()["order"]

    def list(self, **params: object) -> dict:
        response = self._api.get("/api/orders", params=params, headers=self._headers)
        assert response.status_code == 200, response.text
        return response.json()

    def try_track(self, order_id: object) -> Response:
        return self._api.get(f"/api/orders/{order_id}", headers=self._headers)

    def track(self, order_id: object) -> dict:
        response = self.try_track(order_id)
        assert response.status_code == 200, response.text
        return response.json()

    def cancel(self, order_id: object) -> Response:
        return self._api.post(f"/api/orders/{order_id}/cancel", headers=self._headers)


@pytest.fixture
def slow_api(api: TestClient) -> TestClient:
    """The API with the timings above, and with nothing running in the background."""
    api.app.state.settings = api.app.state.settings.model_copy(
        update={
            "order_simulator_enabled": True,
            "order_accepted_after_seconds": 10,
            "order_preparing_after_seconds": 20,
            "order_out_for_delivery_after_seconds": 30,
            "order_delivered_after_seconds": 40,
        }
    )
    return api


@pytest.fixture
def alice(slow_api: TestClient) -> Tracker:
    return Tracker(slow_api)


@pytest.fixture
def db(api: TestClient) -> Iterator[Session]:
    with Session(api.app.state.db_engine) as session:
        yield session


def make_older(db: Session, age: timedelta) -> None:
    """Move every order into the past, as if this much time had gone by."""
    db.rollback()
    db.execute(text("SET LOCAL session_replication_role = replica"))
    columns = ["created_at", "next_step_at", *(f"{status.value}_at" for status in STEPS)]
    db.execute(update(Order).values({name: getattr(Order, name) - age for name in columns}))
    db.commit()


def run_simulator_once(db: Session, limit: int = 100) -> int:
    db.rollback()
    db.execute(text("SET LOCAL lock_timeout = '3s'"))  # Fail instead of waiting forever.
    count = advance_due_orders(db, SIMULATION, limit)
    db.commit()
    return count


def after(order: dict, name: str) -> timedelta | None:
    """How long after the order was placed something happened."""
    if order[name] is None:
        return None
    return datetime.fromisoformat(order[name]) - datetime.fromisoformat(order["placed_at"])


def times(order: dict) -> dict[OrderStatus, timedelta]:
    found = {status: after(order, f"{status.value}_at") for status in STEPS}
    return {status: time for status, time in found.items() if time is not None}


def wait_until(condition: Callable[[], object], seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "It took too long"
        time.sleep(0.02)


# Listing and tracking


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", ""), ("GET", f"/{uuid.uuid4()}"), ("POST", f"/{uuid.uuid4()}/cancel")],
)
def test_a_token_is_required(api: TestClient, method: str, path: str) -> None:
    assert api.request(method, f"/api/orders{path}").status_code == 401


def test_new_order(alice: Tracker, db: Session) -> None:
    order = alice.order()

    assert (order["status"], order["can_cancel"]) == ("placed", True)
    assert times(order) == {}
    assert order["cancelled_at"] is None
    assert alice.track(order["id"]) == order
    assert alice.try_track(order["id"]).headers["Cache-Control"] == "no-store"
    saved = db.scalars(select(Order)).one()
    assert saved.next_step_at - saved.created_at == timedelta(seconds=10)


def test_list_is_newest_first_and_in_pages(alice: Tracker) -> None:
    assert alice.list() == {"total": 0, "limit": 25, "offset": 0, "orders": []}
    orders = [alice.order() for _ in range(5)][::-1]

    assert alice.list() == {"total": 5, "limit": 25, "offset": 0, "orders": orders}
    pages = [alice.list(limit=2, offset=offset) for offset in (0, 2, 4, 6)]
    assert [page["orders"] for page in pages] == [orders[:2], orders[2:4], orders[4:], []]
    assert {page["total"] for page in pages} == {5}


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 51}, {"offset": -1}, {"offset": 10**20}, {"user_id": "x"}]
)
def test_invalid_pages(alice: Tracker, params: dict) -> None:
    response = alice._api.get("/api/orders", params=params, headers=alice._headers)
    assert response.status_code == 422


def test_unknown_orders(alice: Tracker) -> None:
    for request in (alice.try_track, alice.cancel):
        assert_refused(request(uuid.uuid4()), 404, "order_not_found")
        assert request("not-an-id").status_code == 422


def test_users_see_and_cancel_only_their_own_orders(
    slow_api: TestClient, alice: Tracker, db: Session
) -> None:
    bob = Tracker(slow_api)
    order, bobs = alice.order(), bob.order()

    assert [item["id"] for item in alice.list()["orders"]] == [order["id"]]
    assert (bob.list()["total"], [item["id"] for item in bob.list()["orders"]]) == (1, [bobs["id"]])
    for request in (bob.try_track, bob.cancel):
        assert_refused(request(order["id"]), 404, "order_not_found")
        assert request(order["id"]).json() == request(uuid.uuid4()).json()  # Reveals nothing.
    assert alice.track(order["id"]) == order


# The lifecycle


@pytest.mark.parametrize(
    ("age", "status"),
    [
        (9, "placed"),
        (10, "accepted"),
        (29, "accepted"),
        (30, "preparing"),
        (59, "preparing"),
        (60, "out_for_delivery"),
        (99, "out_for_delivery"),
        (100, "delivered"),
        (1_000_000, "delivered"),
    ],
)
def test_catching_up_after_any_time(alice: Tracker, db: Session, age: int, status: str) -> None:
    """As after a restart: every missed step gets the time at which it was due."""
    order = alice.order()
    make_older(db, timedelta(seconds=age))
    run_simulator_once(db)

    tracked = alice.track(order["id"])
    assert tracked["status"] == status
    assert times(tracked) == {step: due for step, due in DUE.items() if due.seconds <= age}
    assert tracked["can_cancel"] is (status in ("placed", "accepted", "preparing"))


def test_one_step_at_a_time_gives_the_same_times(alice: Tracker, db: Session) -> None:
    order = alice.order()
    statuses = []
    for seconds in (10, 20, 30, 40):
        make_older(db, timedelta(seconds=seconds))
        assert run_simulator_once(db) == 1
        assert run_simulator_once(db) == 0  # Nothing else is due.
        statuses.append(alice.track(order["id"])["status"])

    assert statuses == ["accepted", "preparing", "out_for_delivery", "delivered"]
    assert times(alice.track(order["id"])) == DUE


def test_final_orders_never_change(alice: Tracker, db: Session) -> None:
    delivered = alice.order()["id"]
    make_older(db, timedelta(days=1))
    run_simulator_once(db)
    cancelled = alice.order()["id"]
    alice.cancel(cancelled)
    before = alice.list()

    assert run_simulator_once(db) == 0
    assert_refused(alice.cancel(delivered), 409, "order_not_cancellable")
    assert alice.cancel(cancelled).status_code == 200
    assert alice.list() == before
    assert [order["status"] for order in before["orders"]] == ["cancelled", "delivered"]


def test_batches_take_the_oldest_orders_first(alice: Tracker, db: Session) -> None:
    ids = [alice.order()["id"] for _ in range(5)]
    make_older(db, timedelta(seconds=15))
    counts = [run_simulator_once(db, limit=2)]
    assert [alice.track(id)["status"] for id in ids] == ["accepted"] * 2 + ["placed"] * 3

    counts += [run_simulator_once(db, limit=2) for _ in range(3)]
    assert counts == [2, 2, 1, 0]


def test_order_is_a_snapshot_for_its_whole_life(
    slow_api: TestClient, alice: Tracker, db: Session
) -> None:
    order = alice.order()
    change_catalog(slow_api, update(Dish).values(price=999, name="Renamed", prep_minutes=90))
    change_catalog(slow_api, update(Restaurant).values(name="Renamed", is_open=False))
    alice.patch_profile(delivery_address="Somewhere else", diet="veg", budget=1)
    make_older(db, timedelta(seconds=100))
    run_simulator_once(db)

    delivered = alice.track(order["id"])
    assert delivered["status"] == "delivered"
    for name in ("restaurant", "items", "total", "delivery", "eta_minutes"):
        assert delivered[name] == order[name]


# Cancelling


@pytest.mark.parametrize(("age", "status"), [(0, "placed"), (10, "accepted"), (30, "preparing")])
def test_cancelling_before_the_food_leaves(
    alice: Tracker, db: Session, age: int, status: str
) -> None:
    order = alice.order()
    make_older(db, timedelta(seconds=age))
    run_simulator_once(db)
    assert alice.track(order["id"])["status"] == status

    response = alice.cancel(order["id"])
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["can_cancel"]) == ("cancelled", False)
    assert timedelta(seconds=age) <= after(body, "cancelled_at") < timedelta(seconds=age + 9)
    assert times(body) == {step: due for step, due in DUE.items() if due.seconds <= age}
    for name in ("restaurant", "items", "total", "delivery", "eta_minutes"):
        assert body[name] == order[name]

    assert alice.cancel(order["id"]).json() == body  # A retry changes nothing.
    make_older(db, timedelta(days=1))
    assert run_simulator_once(db) == 0
    assert alice.track(order["id"])["status"] == "cancelled"


@pytest.mark.parametrize("is_late", [False, True])
@pytest.mark.parametrize("age", [60, 100])
def test_cancelling_too_late(alice: Tracker, db: Session, age: int, is_late: bool) -> None:
    order = alice.order()
    make_older(db, timedelta(seconds=age))
    if not is_late:  # Otherwise the saved status is still "placed", but the food has left.
        run_simulator_once(db)

    assert_refused(alice.cancel(order["id"]), 409, "order_not_cancellable")
    run_simulator_once(db)
    assert alice.track(order["id"])["cancelled_at"] is None


def test_orders_wait_while_the_simulator_is_off(
    slow_api: TestClient, alice: Tracker, db: Session
) -> None:
    slow_api.app.state.settings = slow_api.app.state.settings.model_copy(
        update={"order_simulator_enabled": False}
    )
    order = alice.order()
    make_older(db, timedelta(days=1))
    assert alice.track(order["id"])["status"] == "placed"
    assert alice.cancel(order["id"]).json()["status"] == "cancelled"


# Races


def test_parallel_cancellations(alice: Tracker) -> None:
    order_id = alice.order()["id"]
    responses = in_parallel([lambda: alice.cancel(order_id)] * 10)
    assert {response.status_code for response in responses} == {200}
    assert len({response.json()["cancelled_at"] for response in responses}) == 1


@contextmanager
def cancelling_while_locked(db: Session, alice: Tracker, order_id: str) -> Iterator[list]:
    """Start a cancellation that has to wait for db to commit, which happens at the end."""
    responses: list[Response] = []
    thread = threading.Thread(target=lambda: responses.append(alice.cancel(order_id)))
    thread.start()
    time.sleep(0.4)
    assert not responses, "The request did not wait"
    yield responses
    db.commit()
    thread.join(timeout=10)


def test_simulator_wins_the_race(alice: Tracker, db: Session) -> None:
    order_id = alice.order()["id"]
    make_older(db, timedelta(seconds=60))
    advance_due_orders(db, SIMULATION)  # Out for delivery, but not committed yet.
    with cancelling_while_locked(db, alice, order_id) as responses:
        pass
    assert_refused(responses[0], 409, "order_not_cancellable")
    assert alice.track(order_id)["status"] == "out_for_delivery"


def test_step_that_becomes_due_while_a_cancellation_waits(alice: Tracker, db: Session) -> None:
    order_id = alice.order()["id"]
    make_older(db, timedelta(seconds=59))
    db.execute(select(Order).with_for_update())
    with cancelling_while_locked(db, alice, order_id) as responses:
        time.sleep(1)
    assert_refused(responses[0], 409, "order_not_cancellable")


def test_cancellation_wins_the_race(slow_api: TestClient, alice: Tracker, db: Session) -> None:
    held, other = alice.order()["id"], alice.order()["id"]
    make_older(db, timedelta(seconds=30))
    with Session(slow_api.app.state.db_engine) as cancelling:
        cancelling.execute(
            select(Order.id).where(Order.id == uuid.UUID(held)).with_for_update()
        )
        assert run_simulator_once(db) == 1  # Skips the locked order without waiting.
    assert alice.track(other)["status"] == "preparing"
    assert alice.cancel(held).json()["status"] == "cancelled"
    assert run_simulator_once(db) == 0


def test_parallel_simulators_take_each_step_once(
    slow_api: TestClient, alice: Tracker, db: Session
) -> None:
    ids = [alice.order()["id"] for _ in range(12)]
    make_older(db, timedelta(seconds=100))

    def work() -> int:
        done = 0
        with Session(slow_api.app.state.db_engine) as session:
            while count := advance_due_orders(session, SIMULATION, limit=2):
                session.commit()
                done += count
        return done

    assert sum(in_parallel([work] * 4)) == 12
    assert all(times(alice.track(id)) == DUE for id in ids)


# The background simulator, with short real delays


def statuses(db: Session) -> set[OrderStatus]:
    db.rollback()
    return set(db.scalars(select(Order.status)))


def running_app(api: TestClient, **changes: object) -> TestClient:
    settings = api.app.state.settings.model_copy(update=FAST | changes)
    return TestClient(create_app(settings))


def test_whole_life_of_an_order(api: TestClient, db: Session) -> None:
    delays = {f"order_{step.value}_after_seconds": 0.5 + i / 10 for i, step in enumerate(STEPS)}
    with running_app(api, **delays) as fast_api:
        alice = Tracker(fast_api)
        order = alice.order()
        seen = [order["status"]]

        def is_delivered() -> bool:
            status = alice.track(order["id"])["status"]
            if status not in seen:
                seen.append(status)
            return status == "delivered"

        wait_until(is_delivered)
        order = alice.track(order["id"])

    assert seen == ["placed", *(step.value for step in STEPS)]
    assert list(times(order).values()) == [
        timedelta(milliseconds=ms) for ms in (500, 1100, 1800, 2600)
    ]


def test_restart_in_the_middle_of_an_order(api: TestClient, db: Session) -> None:
    delays = {"order_out_for_delivery_after_seconds": 1, "order_delivered_after_seconds": 3}
    with running_app(api, **delays) as first_run:
        alice = Tracker(first_run)
        order_id = alice.order()["id"]
        wait_until(lambda: alice.track(order_id)["status"] == "preparing")

    time.sleep(1.2)  # While the server is down, the order should have left.
    assert statuses(db) == {OrderStatus.PREPARING}

    with running_app(api, **delays):
        wait_until(lambda: statuses(db) == {OrderStatus.OUT_FOR_DELIVERY}, 2)
        wait_until(lambda: statuses(db) == {OrderStatus.DELIVERED})
    order = db.scalars(select(Order)).one()
    placed_at = order.created_at
    assert [
        order.accepted_at - placed_at,
        order.preparing_at - placed_at,
        order.out_for_delivery_at - placed_at,
        order.delivered_at - placed_at,
    ] == [timedelta(milliseconds=ms) for ms in (100, 300, 1300, 4300)]


def test_cancellations_race_with_the_running_simulator(api: TestClient, db: Session) -> None:
    """Whatever the outcome, the answer to the user and the saved order must agree."""
    with running_app(api) as fast_api:
        alice = Tracker(fast_api)
        ids = [alice.order()["id"] for _ in range(12)]

        def cancel(position: int) -> Response:
            time.sleep(position * 0.05)
            return alice.cancel(ids[position])

        responses = in_parallel([lambda i=i: cancel(i) for i in range(12)])
        finished = {OrderStatus.DELIVERED, OrderStatus.CANCELLED}
        wait_until(lambda: statuses(db) <= finished)
        for order_id, response in zip(ids, responses):
            expected = {200: "cancelled", 409: "delivered"}[response.status_code]
            assert alice.track(order_id)["status"] == expected


def test_simulator_stops_with_the_server_and_can_be_turned_off(api: TestClient) -> None:
    def is_running() -> bool:
        return any(thread.name == "order-simulator" for thread in threading.enumerate())

    with running_app(api):
        assert is_running()
    assert not is_running()
    with running_app(api, order_simulator_enabled=False):
        assert not is_running()


def test_simulator_survives_a_database_outage(
    api: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    Tracker(api).order()
    make_older(db, timedelta(days=1))
    calls = []

    def fail_at_first(*args: object) -> int:
        calls.append(args)
        if len(calls) <= 3:
            with create_engine("postgresql+psycopg://nobody@127.0.0.1:1/x").connect():
                pass
        return advance_due_orders(*args)

    monkeypatch.setattr("app.simulator.advance_due_orders", fail_at_first)
    simulator = OrderSimulator(api.app.state.db_engine, SIMULATION, 0.01)
    with caplog.at_level(logging.WARNING, logger="app.simulator"):
        simulator.start()
        wait_until(lambda: statuses(db) == {OrderStatus.DELIVERED})
        simulator.stop()

    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        "The order simulator is waiting: OperationalError",
        "The order simulator is working again",
    ]
    assert "127.0.0.1" not in caplog.text


@pytest.mark.parametrize("value", ["0", "-1", "inf", "nan", "86401", "soon"])
def test_invalid_timings_stop_startup(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ORDER_DELIVERED_AFTER_SECONDS", value)
    with pytest.raises(ValidationError, match="order_delivered_after_seconds"):
        Settings(_env_file=None)


def test_timings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for number, step in enumerate(STEPS, start=1):
        monkeypatch.setenv(f"ORDER_{step.name}_AFTER_SECONDS", str(number / 2))
    simulation = Settings(_env_file=None).order_simulation
    assert list(simulation.delays) == STEPS
    assert [delay.total_seconds() for delay in simulation.delays.values()] == [0.5, 1, 1.5, 2]
