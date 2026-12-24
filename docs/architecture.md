# Architecture

Status: the frontend, the backend and its PostgreSQL connection are scaffolded with health checks. There are no tables yet. Everything else below is planned.

## Components

| Component  | Technology                      | Responsibility                                        |
| ---------- | ------------------------------- | ----------------------------------------------------- |
| Frontend   | React, TypeScript, Vite         | Conversational ordering interface                     |
| Backend    | FastAPI                         | Commerce APIs, recommendations and safety guardrails  |
| MCP server | Official Python MCP SDK         | Exposes ordering capabilities to the agent as tools   |
| Database   | PostgreSQL 16, SQLAlchemy, Alembic | Persistence, data access and schema migrations        |
| Local dev  | Docker Compose                  | Runs the services together                            |
| Tests      | Pytest, Vitest                  | Backend and frontend tests                            |

## Principles

- Safety and commerce rules are enforced by deterministic backend code, not by the model.
- Dataset IDs are preserved from the raw files through to the database.
- Secrets come from environment variables and never reach the frontend bundle.

## Database health check

`GET /api/health/db` returns `200` when PostgreSQL accepts a new session and `503` otherwise. It answers within 3 seconds. `GET /api/health` never uses the database.

- **Deadline:** the client enforces it. A connection attempt is cancelled after 2.75 seconds, which leaves time to send the response. Server-side limits such as `statement_timeout` do not help when PostgreSQL is frozen.
- **No query:** the check completes a login and disconnects. Cancelling a query against a frozen server took 13 seconds in testing, because Psycopg waits for the server to acknowledge the cancellation. Cancelling a connection attempt closes the socket immediately and leaves no query behind.
- **Bounded resources:** concurrent requests share one attempt, so each API process opens at most one probe connection. The check runs on the event loop and does not occupy request worker threads.
- **Separate from the session pool:** the check does not report whether the application's own connection pool is exhausted.

The deadline covers only this endpoint. Endpoints that use a database session can still wait on a frozen server and need their own limits when they are added.
