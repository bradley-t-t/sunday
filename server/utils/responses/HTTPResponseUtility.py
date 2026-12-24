"""The voice server's HTTP responses."""

import http
import json

from websockets.datastructures import Headers
from websockets.http11 import Response


def respond(status: int, body, ctype: str = "application/json", length: bool = False) -> Response:
    """An HTTP response: body as JSON unless it is bytes already."""
    data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
    headers = {"Content-Type": ctype, **({"Content-Length": str(len(data))} if length else {})}
    return Response(status, http.HTTPStatus(status).phrase, Headers(headers), data)
