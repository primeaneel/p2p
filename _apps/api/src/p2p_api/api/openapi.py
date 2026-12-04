"""OpenAPI 3.1 specification schema, tags, and security configuration for P2P API."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

TAGS_METADATA: list[dict[str, str]] = [
    {
        "name": "auth",
        "description": "JWT authentication and Telegram WebApp login endpoints",
    },
    {
        "name": "user",
        "description": "User QR payment quotes, order creation, tracking, and dispute endpoints",
    },
    {
        "name": "orders",
        "description": "Merchant Gateway API for payment orders (creation, status, and disputes)",
    },
    {
        "name": "trader",
        "description": "Trader workspace (shifts, bank profiles, order pool, receipt upload, withdrawals)",
    },
    {
        "name": "admin",
        "description": "Admin, dispute resolution center, maintenance toggles, and platform P&L",
    },
    {
        "name": "health",
        "description": "Service health checks and telemetry readiness probes",
    },
    {
        "name": "rates",
        "description": "Reference exchange rate endpoints",
    },
]

SECURITY_SCHEMES: dict[str, dict[str, Any]] = {
    "MerchantApiKey": {
        "type": "apiKey",
        "name": "X-Api-Key",
        "in": "header",
        "description": "Merchant public API key for gateway authentication",
    },
    "MerchantHmacSignature": {
        "type": "apiKey",
        "name": "X-Signature",
        "in": "header",
        "description": "HMAC-SHA256 signature calculated over the raw request payload",
    },
    "TraderKey": {
        "type": "apiKey",
        "name": "X-Trader-Key",
        "in": "header",
        "description": "Trader authentication token",
    },
    "AdminAuth": {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": "Administrator / arbiter Bearer JWT access token",
    },
}


def custom_openapi(app: FastAPI) -> dict[str, Any]:
    """Build and cache OpenAPI 3.1 schema enriched with tags, security schemes, and server URLs."""
    if app.openapi_schema is not None:
        return app.openapi_schema

    schema = get_openapi(
        title="P2P Processing Platform API",
        version="0.1.0",
        summary="High-performance P2P QR Processing Engine",
        description=(
            "OpenAPI 3.1 specification for the P2P Processing Platform by QR codes (SBP / NSPK). "
            "Covers Merchant Gateway API, Merchant Portal, Trader Workspace, Admin & Arbitration Center, "
            "and Observability/Health probes."
        ),
        routes=app.routes,
        tags=TAGS_METADATA,
        servers=[
            {"url": "http://localhost:8000", "description": "Local development server"},
            {"url": "https://api.p2p.example.com", "description": "Production gateway"},
        ],
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", SECURITY_SCHEMES)
    app.openapi_schema = schema
    return schema


def get_openapi_spec(app: FastAPI | None = None) -> dict[str, Any]:
    """Return the generated OpenAPI specification dictionary."""
    if app is None:
        from p2p_api.main import create_app

        target_app = create_app()
    else:
        target_app = app
    return custom_openapi(target_app)
