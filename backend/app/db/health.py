import asyncio
import logging

import psycopg

from app.core.config import Settings

logger = logging.getLogger(__name__)

# The endpoint must answer within 3 seconds. The margin covers a busy event loop: under
# full CPU load, 100 concurrent requests took 0.3 seconds longer than the probe itself.
PROBE_TIMEOUT_SECONDS = 2.0


class DatabaseProbe:
    """Checks that PostgreSQL accepts a new session, within a fixed time.

    The probe opens its own connection and sends no query. Logging in already shows that
    the server responds, and cancelling a connection attempt closes its socket at once.
    Cancelling a query does not: Psycopg first waits up to 10 seconds for the server,
    which never replies if it is frozen.

    Concurrent callers share one attempt, so there is at most one probe connection per
    process. It runs on the event loop and never occupies a request worker thread.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._attempt: asyncio.Task[bool] | None = None

    async def is_available(self) -> bool:
        if self._attempt is None or self._attempt.done():
            self._attempt = asyncio.create_task(self._connect())
        # Without the shield, one cancelled caller would cancel the attempt for all.
        return await asyncio.shield(self._attempt)

    async def _connect(self) -> bool:
        settings = self._settings
        try:
            async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                connection = await psycopg.AsyncConnection.connect(
                    host=settings.postgres_host,
                    port=settings.postgres_port,
                    user=settings.postgres_user,
                    password=settings.postgres_password.get_secret_value(),
                    dbname=settings.postgres_db,
                    application_name="twiggy-genie-health",
                    **settings.database_tls,
                )
                await connection.close()
        except (psycopg.Error, OSError) as exc:  # OSError includes TimeoutError.
            # Driver messages can contain connection details, so log only the error type.
            logger.warning("Database health check failed: %s", type(exc).__name__)
            return False
        return True
