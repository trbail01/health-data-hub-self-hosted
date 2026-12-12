"""Authenticated HTTP API for Health Data Hub."""

from __future__ import annotations

from typing import Any

__all__ = ["create_app"]


def __getattr__(name: str) -> Any:
    """Keep ``create_app`` convenient without eagerly importing the full API."""

    if name == "create_app":
        from health_data_hub.api.app import create_app

        return create_app
    raise AttributeError(name)
