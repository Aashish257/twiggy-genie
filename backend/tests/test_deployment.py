"""The files for the production image and Render, without building or deploying anything."""

import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.dependencies import get_client_ip
from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = (ROOT / "render.yaml").read_text()

CLIENT = "198.51.100.7"
CLOUDFLARE = "172.68.1.1"
RENDER = "10.1.2.3"


def trusted_proxies() -> str:
    value = re.search(r'FORWARDED_ALLOW_IPS\n\s+value: "([^"]+)"', BLUEPRINT)[1]
    return re.sub(r"\\\n\s*", "", value)


def seen_address(connected_from: str, forwarded_for: str) -> str:
    app = FastAPI()

    @app.get("/")
    def address(request: Request) -> str:
        return get_client_ip(request)

    server = ProxyHeadersMiddleware(app, trusted_proxies())
    client = TestClient(server, client=(connected_from, 1234))
    return client.get("/", headers={"X-Forwarded-For": forwarded_for}).json()


def test_the_client_behind_the_proxies_is_recognized() -> None:
    assert seen_address(RENDER, CLIENT) == CLIENT
    assert seen_address(RENDER, f"{CLIENT}, {CLOUDFLARE}") == CLIENT
    assert seen_address(RENDER, f"{CLIENT}, {CLOUDFLARE}, {RENDER}") == CLIENT


def test_clients_cannot_choose_the_address_that_their_logins_count_for() -> None:
    assert seen_address(RENDER, f"203.0.113.9, {CLIENT}, {CLOUDFLARE}") == CLIENT
    assert seen_address(RENDER, f"10.0.0.1, {CLIENT}, {CLOUDFLARE}") == CLIENT
    # Somebody who reaches the server without the proxies.
    assert seen_address(CLIENT, "203.0.113.9") == CLIENT


def test_secrets_are_not_in_the_blueprint() -> None:
    for name, field in Settings.model_fields.items():
        if "SecretStr" not in str(field.annotation) or name.upper() not in BLUEPRINT:
            continue
        setting = re.search(rf"key: {name.upper()}\n\s+(.+)", BLUEPRINT)[1]
        assert setting in ("sync: false", "generateValue: true"), name


def test_every_variable_in_the_blueprint_exists() -> None:
    names = set(re.findall(r"- key: (\w+)", BLUEPRINT)) - {"FORWARDED_ALLOW_IPS"}
    assert names <= {name.upper() for name in Settings.model_fields}


def test_the_image_gets_only_listed_files() -> None:
    rules = [
        line
        for line in (ROOT / ".dockerignore").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert rules[0] == "*"
    allowed = [rule[1:] for rule in rules if rule.startswith("!")]
    assert allowed
    for path in allowed:
        assert path.startswith(("backend/", "frontend/"))
        assert not re.search(r"env|data|evals|tests|raw|\.git", path.removeprefix("backend/app"))
