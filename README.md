# Twiggy Genie

An MCP-powered AI food ordering agent with conversational ordering, secure commerce APIs, personalized recommendations, deterministic safety guardrails, and automated evaluations.

> **Status:** Milestone 1, project setup. There is no runnable application yet.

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

You need Python 3, Node.js with npm, and Docker with Docker Compose.

1. Copy the environment template with `cp .env.example .env`, then set `POSTGRES_PASSWORD`.
2. Add the dataset by following [data/README.md](data/README.md).

See [docs/architecture.md](docs/architecture.md) for the planned design.
