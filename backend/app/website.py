"""Serves the built website from the same address as the API.

Vite does this in development. In production, one service answers for everything.
"""

import os
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.routing import Match, Mount
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Everything comes from this address, so injected markup cannot load or send anything elsewhere,
# and no other website can show the approval buttons in a frame. React sets widths as styles.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# The browser ignores this over plain HTTP, such as on localhost.
STRICT_TRANSPORT_SECURITY = "max-age=31536000"


class _Files(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        is_asset = path.split(os.sep)[0] == "assets"
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or is_asset:
                raise
            # A page such as /orders. The website itself decides what to show there.
            response = await super().get_response("index.html", scope)
        # The names of assets change with their content. Everything else must be checked again,
        # so that a new version is seen at once.
        is_permanent = is_asset and response.status_code in (200, 304)
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if is_permanent else "no-cache"
        )
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["Strict-Transport-Security"] = STRICT_TRANSPORT_SECURITY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response


class Website(Mount):
    """All paths except those of the API and the MCP server, whose errors must stay JSON."""

    def __init__(self, directory: Path) -> None:
        super().__init__("/", _Files(directory=directory, html=True), name="website")

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope.get("path", "").split("/")[1:2] in (["api"], ["mcp"]):
            return Match.NONE, {}
        return super().matches(scope)
