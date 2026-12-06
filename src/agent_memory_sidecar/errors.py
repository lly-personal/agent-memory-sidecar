"""Structured domain errors for Agent Memory Sidecar."""

from __future__ import annotations

from typing import Any


class CoreError(Exception):
    def __init__(self, code: str, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
