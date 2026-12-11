"""The one error format for the API (02-ARCHITECTURE.md §19.4).

`raise not_found("client")` returns HTTP 404 with:
    {"error": {"code": "not_found", "reason": "NOT_FOUND", "message": "That client was not found.",
               "fix": "Check the link or go back to Home.", "retryable": false, "details": {}}}
`message` and `fix` are plain English, safe to show on screen.
"""

from __future__ import annotations

from typing import Any

HTTP_STATUS = {
    "session_expired": 401,
    "refused": 403,
    "not_found": 404,
    "changed": 409,
    "invalid": 422,
    "rate_limited": 429,
    "server": 500,
}


class TivorError(Exception):
    def __init__(self, code: str, reason: str, message: str, fix: str,
                 retryable: bool = False, details: dict[str, Any] | None = None) -> None:
        if code not in HTTP_STATUS:
            raise ValueError(f"unknown error code {code!r}")
        super().__init__(message)
        self.code, self.reason, self.message, self.fix = code, reason, message, fix
        self.retryable = retryable
        self.details = details or {}

    @property
    def http_status(self) -> int:
        return HTTP_STATUS[self.code]

    def to_envelope(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "reason": self.reason, "message": self.message,
                          "fix": self.fix, "retryable": self.retryable, "details": self.details}}


def not_found(what: str) -> TivorError:
    return TivorError("not_found", "NOT_FOUND", f"That {what} was not found.", "Check the link or go back to Home.")
