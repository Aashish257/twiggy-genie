# One image with the website, the API and the MCP server.
#
#   docker build -t twiggy-genie .

FROM node:24-slim AS website
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-trixie AS packages
RUN python -m venv /venv
COPY backend/requirements.lock ./
# Only prebuilt packages with known checksums, so that no compiler is needed.
RUN /venv/bin/pip install --no-cache-dir --require-hashes --only-binary :all: -r requirements.lock

FROM python:3.12-slim-trixie
ENV PATH=/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    # The database driver brings its own OpenSSL, which does not find the system's certificate
    # authorities by itself. Without this, no server passes "verify-full".
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    POSTGRES_SSLMODE=verify-full \
    WEBSITE_DIR=/srv/website
WORKDIR /srv/backend
COPY --from=packages /venv /venv
COPY backend/ ./
COPY --from=website /build/frontend/dist /srv/website
# Compiled now, because the server cannot write here, and small instances start slowly.
RUN python -m compileall -q app migrations && useradd --system --no-create-home genie
USER genie
EXPOSE 8000
CMD ["sh", "./start.sh"]
