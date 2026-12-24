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
