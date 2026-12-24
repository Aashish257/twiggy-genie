# Twiggy Genie

An MCP-powered AI food ordering agent with conversational ordering, secure commerce APIs, personalized recommendations, deterministic safety guardrails, and automated evaluations.

> **Status:** Milestone 1. The backend has API and database health endpoints, and the frontend shows whether it can reach the API. Ordering features are not implemented yet.

## Objectives

- **Conversational ordering:** find restaurants and dishes and place orders in natural language.
- **Secure commerce APIs:** validate every request on the server.
- **Personalized recommendations:** suggest dishes that suit the user's preferences.
- **Deterministic guardrails:** enforce safety rules in code, not by relying on the model.
- **Automated evaluations:** measure agent behaviour repeatably.

## Stack

| Area              | Technology                      |
| ----------------- | ------------------------------- |
| Frontend          | React, TypeScript, Vite         |
| Backend           | FastAPI                         |
| Database          | PostgreSQL 16, SQLAlchemy 2, Psycopg 3, Alembic |
| Agent tools       | Official Python MCP SDK         |
| Local environment | Docker Compose                  |
| Testing           | Pytest, Vitest                  |

## Repository layout

```text
backend/    FastAPI application and MCP server
frontend/   React application
data/       Local dataset (raw files are not tracked)
docs/       Project documentation
scripts/    Development and data scripts
```

## Getting started

You need Python 3.12 with `venv`, Node.js 22.12 or later with npm, and Docker with Docker Compose. On Ubuntu 24.04, `sudo apt-get install python3.12-venv` adds `venv` support.

Install everything from the repository root:

```bash
cp .env.example .env    # then set POSTGRES_PASSWORD in .env

cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'

cd ../frontend
npm ci
```

The dataset is not needed to run the current application. To add it, follow [data/README.md](data/README.md).

## Run

Start PostgreSQL from the repository root and wait until it is healthy:

```bash
docker compose up -d --wait db
```

Then start each server in its own terminal, also from the repository root:

```bash
cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend && npm run dev
```

Open <http://localhost:5173>. The page shows `Backend: Connected` when it can reach the API. The API docs are at <http://localhost:8000/docs>.

| Endpoint             | Checks              | Responses                                    |
| -------------------- | ------------------- | -------------------------------------------- |
| `GET /api/health`    | API process only    | `200`                                        |
| `GET /api/health/db` | Database connection | `200`, or `503` if the database is unavailable |

The database check answers within 3 seconds, even if PostgreSQL accepts connections but has stopped responding. See [the design notes](docs/architecture.md#database-health-check).

## Database

| Task                     | Directory       | Command                                                   |
| ------------------------ | --------------- | --------------------------------------------------------- |
| Check status             | Repository root | `docker compose ps`                                       |
| Stop, keeping data       | Repository root | `docker compose down`                                     |
| Create a migration       | `backend/`      | `.venv/bin/alembic revision --autogenerate -m "message"`  |
| Apply migrations         | `backend/`      | `.venv/bin/alembic upgrade head`                          |

There are no migrations yet. Data is kept in the `twiggy-genie_postgres_data` Docker volume. **`docker compose down -v` permanently deletes it.**

PostgreSQL applies `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` only when it first creates the volume. Changing them in `.env` later does not change the existing database.

## Test and build

| Check            | Directory   | Command            |
| ---------------- | ----------- | ------------------ |
| Backend tests    | `backend/`  | `.venv/bin/pytest` |
| Database tests   | `backend/`  | `.venv/bin/pytest -m integration` |
| Frontend tests   | `frontend/` | `npm test`         |
| Frontend lint    | `frontend/` | `npm run lint`     |
| Production build | `frontend/` | `npm run build`    |

The database tests need PostgreSQL running. The default backend tests do not.

## Configuration

Docker Compose and both applications read the `.env` file at the repository root. Environment variables take precedence. Restart the servers after a change.

| Variable            | Used by          | Default                                       | Purpose                                                              |
| ------------------- | ---------------- | --------------------------------------------- | -------------------------------------------------------------------- |
| `CORS_ORIGINS`      | Backend          | Port 5173 on `localhost` and `127.0.0.1`      | Comma-separated browser origins allowed to call the API directly     |
| `POSTGRES_USER`     | Compose, backend | `twiggy`                                      | Database user                                                        |
| `POSTGRES_PASSWORD` | Compose, backend | None (required)                               | Database password                                                    |
| `POSTGRES_DB`       | Compose, backend | `twiggy_genie`                                | Database name                                                        |
| `POSTGRES_HOST`     | Backend          | `localhost`                                   | Database host                                                        |
| `POSTGRES_PORT`     | Compose, backend | `5432`                                        | Database port on this machine                                        |
| `BACKEND_URL`       | Vite servers     | `http://localhost:8000`                       | Where `/api` requests are proxied in development and preview         |
| `VITE_API_BASE_URL` | Frontend bundle  | Empty (same origin)                           | Backend URL for direct calls; fixed at build time and publicly visible |

See [docs/architecture.md](docs/architecture.md) for the planned design.
