"""Moves orders on in the background while the server runs.

It keeps nothing in memory. The database holds what is due, so stopping or killing the
server at any moment loses nothing, and several servers can run it at the same time.
"""

import logging
import threading

from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.lifecycle import Simulation, advance_due_orders

STOP_TIMEOUT_SECONDS = 5
BATCH_SIZE = 100

logger = logging.getLogger(__name__)


class OrderSimulator:
    def __init__(self, engine: Engine, simulation: Simulation, interval_seconds: float) -> None:
        self._engine = engine
        self._simulation = simulation
        self._interval_seconds = interval_seconds
        self._stopping = threading.Event()
        # A daemon, so that a frozen database cannot keep the server from exiting.
        self._thread = threading.Thread(target=self._run, name="order-simulator", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Finish the current batch and stop."""
        self._stopping.set()
        self._thread.join(STOP_TIMEOUT_SECONDS)

    def _run(self) -> None:
        is_failing = False
        while not self._stopping.is_set():
            has_more = False
            try:
                with Session(self._engine) as session:
                    count = advance_due_orders(session, self._simulation, BATCH_SIZE)
                    session.commit()
                has_more = count == BATCH_SIZE
                if is_failing:
                    logger.warning("The order simulator is working again")
                is_failing = False
            except OperationalError as error:
                # Keep trying until the database is back, but log it only once. The full
                # error would include the database's address.
                if not is_failing:
                    logger.warning("The order simulator is waiting: %s", type(error).__name__)
                is_failing = True
            except Exception:
                if not is_failing:
                    logger.exception("The order simulator failed and will keep trying")
                is_failing = True
            if not has_more:
                self._stopping.wait(self._interval_seconds)
