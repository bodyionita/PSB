"""The quiz's one error type: an HTTP status, a stable code for the UI, a Romanian message."""

from __future__ import annotations


class CupaError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
