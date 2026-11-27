"""Compatibility entrypoint delegating to p2p_api.main:app."""

from p2p_api.main import app, create_app

__all__ = ["app", "create_app"]
