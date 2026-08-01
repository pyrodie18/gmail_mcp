"""HTTP middleware for Gmail MCP."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from gmail_mcp.security import constant_time_equals, extract_bearer_token


class BearerAuthMiddleware:
    """Protect MCP routes with a static bearer token."""

    def __init__(self, app: Callable, bearer_token: str) -> None:
        """
        Create bearer authentication middleware.

        Args:
            app (Callable): Downstream ASGI app.
            bearer_token (str): Expected bearer token.
        """
        self.app = app
        self.bearer_token = bearer_token

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        """
        Authenticate MCP requests before forwarding them.

        Args:
            scope (dict): ASGI scope.
            receive (Callable): ASGI receive callable.
            send (Callable): ASGI send callable.

        Returns:
            None: The response is sent through ASGI.
        """
        if scope["type"] != "http" or not scope.get("path", "").startswith("/mcp"):
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        token = extract_bearer_token(request.headers)
        if token and constant_time_equals(token, self.bearer_token):
            await self.app(scope, receive, send)
            return

        response = JSONResponse({"error": "unauthorized"}, status_code=401)
        await response(scope, receive, send)


AdminHandler = Callable[[Request], Awaitable[Response]]
