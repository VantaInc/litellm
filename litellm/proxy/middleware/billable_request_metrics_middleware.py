"""
Counts HTTP requests to LLM inference, MCP, and A2A endpoints for the local
GatewayRequestSink (source of truth for SGR on the admin UI; see
litellm.proxy.db.gateway_request_tracking).

When no sink is present the middleware is a transparent pass-through.
"""

import threading
from collections.abc import Callable
from enum import Enum
from typing import Final, Literal, Protocol, runtime_checkable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from litellm._logging import verbose_proxy_logger
from litellm.rust_bridge._rust import classify_billable_route


class BillableCategory(str, Enum):
    LLM = "llm"
    MCP = "mcp"
    A2A = "a2a"


@runtime_checkable
class GatewayRequestSink(Protocol):
    """
    Records every classified request, 2xx or not, for the SGR dashboard.

    The deployment that served a request is deliberately not part of what it
    records, because the dashboard aggregates by route and a per-deployment
    dimension would only multiply the rows it has to sum back together.
    """

    def record(self, *, category: BillableCategory, route: str, status_code: int) -> None: ...


def classify_billable_request(path: str, method: str = "POST") -> tuple[BillableCategory, str] | None:
    """
    Map a request path to its (category, normalized route), or None if not billable.

    The route table lives in Rust (litellm-core-utils billable_route) and is
    shared with the Rust gateway's request volume middleware, so both sides of
    a gateway in front of the proxy count the same requests under the same
    routes.
    """
    classified: Final = classify_billable_route(path, method)
    if classified is None:
        return None
    category, route = classified
    return (BillableCategory(category), route)


class _RequestLineFields(Protocol):
    def get(self, key: Literal["path", "method"], default: str, /) -> str: ...


class _ResponseStartFields(Protocol):
    def __getitem__(self, key: Literal["status"], /) -> int: ...


def _request_line_fields(scope: _RequestLineFields) -> _RequestLineFields:
    return scope


def _response_start_fields(message: _ResponseStartFields) -> _ResponseStartFields:
    return message


class BillableRequestMetricsMiddleware:
    """
    Pure ASGI middleware that classifies each request once and records it to
    the SGR sink (any status). Modeled on InFlightRequestsMiddleware: it wraps
    `send`, reads the final status off `http.response.start`, and never blocks
    or fails the request path.
    """

    def __init__(
        self,
        app: ASGIApp,
        sink: GatewayRequestSink | None = None,
        sink_factory: Callable[[], GatewayRequestSink | None] | None = None,
    ) -> None:
        self.app = app
        self.sink = sink
        self._sink_factory = sink_factory
        self._sink_resolved = sink_factory is None
        self._sink_resolve_lock = threading.Lock()

    def _resolve_sink(self) -> GatewayRequestSink | None:
        if self._sink_resolved:
            return self.sink
        with self._sink_resolve_lock:
            if not self._sink_resolved:
                factory: Final = self._sink_factory
                self.sink = factory() if factory is not None else self.sink
                self._sink_resolved = True
        return self.sink

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        sink: Final = self._resolve_sink()
        if sink is None:
            await self.app(scope, receive, send)
            return

        request_line: Final = _request_line_fields(scope)
        classification: Final = classify_billable_request(
            request_line.get("path", ""), request_line.get("method", "POST")
        )
        if classification is None:
            await self.app(scope, receive, send)
            return

        category, route = classification
        status_code = 0

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                response_start: Final = _response_start_fields(message)
                status_code = response_start["status"]
            await send(message)

        await self.app(scope, receive, send_wrapper)

        try:
            sink.record(category=category, route=route, status_code=status_code)
        except Exception:  # noqa: BLE001 -- metering must never fail a request that was already served
            verbose_proxy_logger.warning("gateway request metering failed for %s", route, exc_info=True)
