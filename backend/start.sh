#!/bin/sh
# Starts the production server. The Dockerfile runs this.
set -eu

PORT="${PORT:-8000}"
# Genie reaches the MCP server inside this container.
export AGENT_MCP_URL="${AGENT_MCP_URL:-http://127.0.0.1:$PORT/mcp}"

# Render sets RENDER_EXTERNAL_HOSTNAME. A variable that you set yourself wins.
if [ -n "${RENDER_EXTERNAL_HOSTNAME:-}" ]; then
    export MCP_ALLOWED_HOSTS="${MCP_ALLOWED_HOSTS:-127.0.0.1:*,$RENDER_EXTERNAL_HOSTNAME}"
    export CORS_ORIGINS="${CORS_ORIGINS:-https://$RENDER_EXTERNAL_HOSTNAME}"
fi

# The server does not start if this fails, so the previous version stays online.
python -m app.db.prepare

# One process only: conversations and attempt limits are kept in its memory.
# Uvicorn reads the trusted proxies from FORWARDED_ALLOW_IPS.
exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers 1 --timeout-graceful-shutdown 20
