# Twiggy Genie

An MCP-powered AI food ordering agent with conversational ordering, secure commerce APIs, personalized recommendations, deterministic safety guardrails, and automated evaluations.

> **Status:** Milestone 1. The backend has a health endpoint and the frontend shows whether it can reach it. Ordering features are not implemented yet.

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
| Database          | PostgreSQL, SQLAlchemy, Alembic |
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

You need Python 3.12 with `venv`, Node.js 22.12 or later with npm, and Docker with Docker Compose for later milestones. On Ubuntu 24.04, `sudo apt-get install python3.12-venv` adds `venv` support.

Install everything from the repository root:

```bash
cp .env.example .env    # optional for now: the defaults work locally

cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'

cd ../frontend
npm ci
```

The dataset is not needed to run the current application. To add it, follow [data/README.md](data/README.md).

## Run

Start each server in its own terminal, from the repository root:

```bash
cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend && npm run dev
```

Open <http://localhost:5173>. The page shows `Backend: Connected` when it can reach the API. The health endpoint is <http://localhost:8000/api/health>, and the API docs are at <http://localhost:8000/docs>.

## Test and build

| Check            | Directory   | Command            |
| ---------------- | ----------- | ------------------ |
| Backend tests    | `backend/`  | `.venv/bin/pytest` |
| Frontend tests   | `frontend/` | `npm test`         |
| Frontend lint    | `frontend/` | `npm run lint`     |
| Production build | `frontend/` | `npm run build`    |

## Configuration

Both applications read the `.env` file at the repository root. Environment variables take precedence. Restart the servers after a change.

| Variable            | Used by          | Default                                       | Purpose                                                              |
| ------------------- | ---------------- | --------------------------------------------- | -------------------------------------------------------------------- |
| `CORS_ORIGINS`      | Backend          | Port 5173 on `localhost` and `127.0.0.1`      | Comma-separated browser origins allowed to call the API directly     |
| `BACKEND_URL`       | Vite servers     | `http://localhost:8000`                       | Where `/api` requests are proxied in development and preview         |
| `VITE_API_BASE_URL` | Frontend bundle  | Empty (same origin)                           | Backend URL for direct calls; fixed at build time and publicly visible |

See [docs/architecture.md](docs/architecture.md) for the planned design.
