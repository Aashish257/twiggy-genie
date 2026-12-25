"""The MCP server, through which AI assistants use Twiggy Genie at /mcp.

It is stateless: every request carries its own token and is complete by itself, so no
identity is kept between requests and any server process can answer any of them.
"""

import uuid

from anyio import to_thread
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.applications import Starlette

from app.authentication import AuthenticatedUser, authenticate
from app.core.config import Settings

MCP_PATH = "/mcp"


class BearerTokenVerifier(TokenVerifier):
    """Accepts the same tokens as the REST API. The SDK calls it for every HTTP request."""

    def __init__(self, engine: Engine, settings: Settings) -> None:
        self._engine = engine
        self._settings = settings

    async def verify_token(self, token: str) -> AccessToken | None:
        # The database driver blocks, so run it in a thread and keep the event loop free.
        user = await to_thread.run_sync(self._authenticate, token)
        if user is None:
            return None
        return AccessToken(token=token, client_id="twiggy-genie", scopes=[], subject=str(user.id))

    def _authenticate(self, token: str) -> AuthenticatedUser | None:
        with Session(self._engine) as session:
            return authenticate(session, token, self._settings)


def current_user_id() -> uuid.UUID:
    """Return the user who sent the current MCP request. For use inside tools.

    Never take the user from a tool's arguments, because the model chooses those.
    """
    access_token = get_access_token()
    if access_token is None or access_token.subject is None:
        raise RuntimeError("There is no authenticated MCP request")
    return uuid.UUID(access_token.subject)


def create_mcp_server(engine: Engine, settings: Settings) -> MCPServer:
    return MCPServer(
        "Twiggy Genie",
        instructions="Order food from restaurants in India for the signed-in user.",
        # By default the SDK would change the logging of the whole program.
        log_level=None,
        token_verifier=BearerTokenVerifier(engine, settings),
        auth=AuthSettings(
            # Required by the SDK, but published only together with resource_server_url.
            # That stays unset, because clients get tokens from the REST API, not by OAuth.
            issuer_url="http://localhost:8000",
            resource_server_url=None,
        ),
    )


def create_mcp_app(server: MCPServer, settings: Settings) -> Starlette:
    """Return the web app for /mcp. It must be created before server.session_manager is used."""
    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        # Stops a website from reaching this server through a hostname that it controls.
        transport_security=TransportSecuritySettings(
            allowed_hosts=settings.mcp_allowed_hosts, allowed_origins=settings.cors_origins
        ),
    )
