"""OpenAPI specification and client/types code generation for P2P API."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

if TYPE_CHECKING:
    pass

TAGS_METADATA: list[dict[str, str]] = [
    {
        "name": "orders",
        "description": "Merchant Gateway API for payment orders (creation, status, and disputes)",
    },
    {
        "name": "merchant-portal",
        "description": "Merchant self-service portal (profile, balances, registry, 2FA, withdrawals)",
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
    "AdminKey": {
        "type": "apiKey",
        "name": "X-Admin-Key",
        "in": "header",
        "description": "Administrator / arbiter secret key",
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


def _resolve_ts_type(
    prop_schema: Any, schemas: dict[str, Any], indent_level: int = 1
) -> str:
    """Recursively convert OpenAPI property schema to TypeScript type string."""
    if not isinstance(prop_schema, dict):
        return "unknown"

    if "$ref" in prop_schema:
        ref_name = prop_schema["$ref"].split("/")[-1]
        return ref_name

    if "anyOf" in prop_schema:
        types = [
            _resolve_ts_type(sub, schemas, indent_level) for sub in prop_schema["anyOf"]
        ]
        # Remove duplicate types
        unique_types = sorted(set(types), key=lambda x: (x == "null", x))
        return " | ".join(unique_types) if unique_types else "unknown"

    if "oneOf" in prop_schema:
        types = [
            _resolve_ts_type(sub, schemas, indent_level) for sub in prop_schema["oneOf"]
        ]
        return " | ".join(sorted(set(types))) if types else "unknown"

    if "allOf" in prop_schema:
        types = [
            _resolve_ts_type(sub, schemas, indent_level) for sub in prop_schema["allOf"]
        ]
        return " & ".join(types) if types else "unknown"

    if "enum" in prop_schema:
        return " | ".join(json.dumps(val) for val in prop_schema["enum"])

    schema_type = prop_schema.get("type")
    if isinstance(schema_type, list):
        types = []
        for st in schema_type:
            types.append("null" if st == "null" else _map_primitive_type(st))
        return " | ".join(sorted(set(types)))

    if schema_type == "array":
        items = prop_schema.get("items", {})
        item_type = _resolve_ts_type(items, schemas, indent_level)
        if " | " in item_type or " & " in item_type:
            return f"({item_type})[]"
        return f"{item_type}[]"

    if (
        schema_type == "object"
        or "properties" in prop_schema
        or "additionalProperties" in prop_schema
    ):
        add_props = prop_schema.get("additionalProperties")
        if add_props is True or add_props == {}:
            return "Record<string, unknown>"
        if add_props is False and not prop_schema.get("properties"):
            return "Record<string, never>"
        if isinstance(add_props, dict):
            val_type = _resolve_ts_type(add_props, schemas, indent_level + 1)
            return f"Record<string, {val_type}>"
        if not prop_schema.get("properties"):
            return "Record<string, unknown>"

    return _map_primitive_type(str(schema_type or "any"))


def _map_primitive_type(type_name: str) -> str:
    mapping = {
        "string": "string",
        "integer": "number",
        "number": "number",
        "boolean": "boolean",
        "null": "null",
        "any": "unknown",
    }
    return mapping.get(type_name, "unknown")


def generate_typescript_declarations(spec: dict[str, Any]) -> str:
    """Generate clean TypeScript interfaces, enums, and API endpoints map from OpenAPI spec."""
    lines: list[str] = [
        "/**",
        " * Auto-generated TypeScript definitions for P2P Processing Platform API.",
        " * Generated by p2p_api.codegen from OpenAPI 3.1 specification.",
        " * DO NOT EDIT DIRECTLY.",
        " */",
        "",
        "/* ============================================================================",
        " * Components / Schemas",
        " * ============================================================================ */",
        "",
    ]

    components = spec.get("components", {})
    schemas: dict[str, Any] = components.get("schemas", {})

    # Sort schemas alphabetically
    for schema_name in sorted(schemas.keys()):
        schema_dict = schemas[schema_name]
        description = schema_dict.get("description")
        if description:
            lines.append("/**")
            for line in description.strip().splitlines():
                lines.append(f" * {line}")
            lines.append(" */")

        # Handle Enums
        if "enum" in schema_dict:
            values = schema_dict["enum"]
            union_str = " | ".join(json.dumps(v) for v in values)
            lines.append(f"export type {schema_name} = {union_str};")
            lines.append("")
            continue

        # Handle Object Interfaces
        properties: dict[str, Any] = schema_dict.get("properties", {})
        required_fields = set(schema_dict.get("required", []))

        if properties or schema_dict.get("type") == "object":
            lines.append(f"export interface {schema_name} {{")
            for prop_name, prop_schema in sorted(properties.items()):
                prop_desc = prop_schema.get("description") or prop_schema.get("title")
                is_required = prop_name in required_fields
                prop_type = _resolve_ts_type(prop_schema, schemas, indent_level=1)
                clean_name = (
                    prop_name if prop_name.isidentifier() else json.dumps(prop_name)
                )
                opt_marker = "" if is_required else "?"
                if prop_desc:
                    lines.append(f"  /** {prop_desc} */")
                lines.append(f"  {clean_name}{opt_marker}: {prop_type};")
            lines.append("}")
            lines.append("")
        else:
            # Fallback type alias
            fallback_type = _resolve_ts_type(schema_dict, schemas)
            lines.append(f"export type {schema_name} = {fallback_type};")
            lines.append("")

    # Generate Endpoint Types
    lines.append(
        "/* ============================================================================"
    )
    lines.append(" * Endpoints Mapping & Operations")
    lines.append(
        " * ============================================================================ */"
    )
    lines.append("")
    lines.append("export interface ApiEndpoints {")

    paths = spec.get("paths", {})
    for path, methods in sorted(paths.items()):
        for method, op_info in sorted(methods.items()):
            if method.lower() not in (
                "get",
                "post",
                "put",
                "patch",
                "delete",
                "options",
                "head",
            ):
                continue
            endpoint_key = f"{method.upper()} {path}"
            summary = op_info.get("summary") or op_info.get("description")
            if summary:
                lines.append(f"  /** {summary} */")
            lines.append(f"  {json.dumps(endpoint_key)}: {{")

            # Request Body
            req_body = op_info.get("requestBody", {})
            content = req_body.get("content", {})
            json_body = content.get("application/json", {})
            if json_body.get("schema"):
                req_type = _resolve_ts_type(json_body["schema"], schemas)
                lines.append(f"    requestBody: {req_type};")

            # Responses
            responses = op_info.get("responses", {})
            success_res = responses.get("200") or responses.get("201") or {}
            res_content = success_res.get("content", {})
            res_json = res_content.get("application/json", {})
            if res_json.get("schema"):
                res_type = _resolve_ts_type(res_json["schema"], schemas)
                lines.append(f"    response: {res_type};")
            else:
                lines.append("    response: unknown;")

            lines.append("  };")

    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def generate_python_client(spec: dict[str, Any]) -> str:
    """Generate a typed async HTTP client module in Python using httpx."""
    title = spec.get("info", {}).get("title", "P2P API")
    version = spec.get("info", {}).get("version", "0.1.0")

    code = f'''"""Auto-generated async Python client for {title} (v{version}).

Generated by p2p_api.codegen from OpenAPI 3.1 specification.
DO NOT EDIT DIRECTLY.
"""

from __future__ import annotations

from typing import Any

import httpx


class P2PApiClient:
    """Lightweight async HTTP client for P2P Processing Platform."""

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        trader_key: str | None = None,
        admin_key: str | None = None,
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_secret = api_secret
        self.trader_key = trader_key
        self.admin_key = admin_key
        self.timeout = timeout
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(
            base_url=self.base_url, timeout=self.timeout
        )

    async def __aenter__(self) -> P2PApiClient:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close()

    async def close(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    def _default_headers(self, role: str = "merchant") -> dict[str, str]:
        headers: dict[str, str] = {{"Accept": "application/json"}}
        if role == "merchant" and self.api_key:
            headers["X-Api-Key"] = self.api_key
        elif role == "trader" and self.trader_key:
            headers["X-Trader-Key"] = self.trader_key
        elif role == "admin" and self.admin_key:
            headers["X-Admin-Key"] = self.admin_key
        return headers

    # --- Health Endpoints ---
    async def get_health(self) -> dict[str, Any]:
        """Check system readiness and telemetry status."""
        resp = await self._client.get("/health/live")
        resp.raise_for_status()
        return resp.json()

    # --- Merchant Endpoints ---
    async def create_order(
        self,
        *,
        merchant_order_id: str,
        amount_rub: str,
        qr_payload: str,
        webhook_url: str,
        signature: str | None = None,
    ) -> dict[str, Any]:
        """Create a new payment order with locked USDT rate."""
        payload = {{
            "merchant_order_id": merchant_order_id,
            "amount_rub": amount_rub,
            "qr_payload": qr_payload,
            "webhook_url": webhook_url,
        }}
        headers = self._default_headers("merchant")
        if signature:
            headers["X-Signature"] = signature
        resp = await self._client.post(
            "/v1/orders/create", json=payload, headers=headers
        )
        resp.raise_for_status()
        return resp.json()

    async def get_order(self, order_id: str) -> dict[str, Any]:
        """Fetch order details and receipt link."""
        resp = await self._client.get(
            f"/v1/orders/{{order_id}}", headers=self._default_headers("merchant")
        )
        resp.raise_for_status()
        return resp.json()

    async def get_merchant_profile(self) -> dict[str, Any]:
        """Fetch merchant profile, balances, and 2FA status."""
        resp = await self._client.get(
            "/v1/merchant/profile", headers=self._default_headers("merchant")
        )
        resp.raise_for_status()
        return resp.json()

    async def get_merchant_balances(self) -> dict[str, Any]:
        """Fetch merchant available and frozen balances."""
        resp = await self._client.get(
            "/v1/merchant/balances", headers=self._default_headers("merchant")
        )
        resp.raise_for_status()
        return resp.json()

    # --- Trader Endpoints ---
    async def get_trader_profile(self) -> dict[str, Any]:
        """Fetch trader profile, shift status, and USDT balances."""
        resp = await self._client.get(
            "/v1/trader/me", headers=self._default_headers("trader")
        )
        resp.raise_for_status()
        return resp.json()

    async def toggle_trader_shift(
        self,
        *,
        is_online: bool,
        min_order_rub: str | None = None,
        max_order_rub: str | None = None,
    ) -> dict[str, Any]:
        """Toggle trader shift online or offline."""
        payload: dict[str, Any] = {{"is_online": is_online}}
        if min_order_rub:
            payload["min_order_rub"] = min_order_rub
        if max_order_rub:
            payload["max_order_rub"] = max_order_rub
        resp = await self._client.post(
            "/v1/trader/shift", json=payload, headers=self._default_headers("trader")
        )
        resp.raise_for_status()
        return resp.json()

    async def get_order_pool(self, **params: Any) -> list[dict[str, Any]]:
        """Fetch available FCFS orders from the pool."""
        resp = await self._client.get(
            "/v1/trader/orders/pool",
            params=params,
            headers=self._default_headers("trader"),
        )
        resp.raise_for_status()
        return resp.json()

    async def accept_order(self, order_id: str) -> dict[str, Any]:
        """Accept an order and lock escrow from Available to Frozen."""
        resp = await self._client.post(
            f"/v1/trader/orders/{{order_id}}/accept",
            headers=self._default_headers("trader"),
        )
        resp.raise_for_status()
        return resp.json()

    # --- Admin Endpoints ---
    async def set_maintenance_mode(self, enabled: bool) -> dict[str, Any]:
        """Toggle platform-wide maintenance mode."""
        resp = await self._client.post(
            "/v1/admin/maintenance",
            json={{"enabled": enabled}},
            headers=self._default_headers("admin"),
        )
        resp.raise_for_status()
        return resp.json()

    async def get_disputes(self, unresolved_only: bool = True) -> list[dict[str, Any]]:
        """Fetch active dispute resolution queue."""
        resp = await self._client.get(
            "/v1/admin/disputes",
            params={{"unresolved_only": unresolved_only}},
            headers=self._default_headers("admin"),
        )
        resp.raise_for_status()
        return resp.json()
'''
    return code


def export_artifacts(
    *,
    out_dir: Path | str,
    spec: dict[str, Any] | None = None,
    generate_json: bool = True,
    generate_ts: bool = True,
    generate_py: bool = True,
    check_only: bool = False,
) -> dict[str, Path]:
    """Write generated OpenAPI schema, TypeScript definitions, and Python client to out_dir."""
    output_path = Path(out_dir)
    openapi_spec = spec or get_openapi_spec()

    artifacts: dict[str, str] = {}
    if generate_json:
        artifacts["openapi.json"] = json.dumps(openapi_spec, indent=2) + "\n"
    if generate_ts:
        artifacts["types.ts"] = generate_typescript_declarations(openapi_spec)
    if generate_py:
        artifacts["client.py"] = generate_python_client(openapi_spec)

    result_paths: dict[str, Path] = {}

    if check_only:
        mismatched: list[str] = []
        for filename, expected_content in artifacts.items():
            target_file = output_path / filename
            if not target_file.exists():
                mismatched.append(f"{target_file} is missing")
                continue
            current_content = target_file.read_text(encoding="utf-8")
            if current_content != expected_content:
                mismatched.append(
                    f"{target_file} content does not match codegen output"
                )

        if mismatched:
            error_msg = "\n".join(mismatched)
            raise ValueError(f"OpenAPI codegen drift detected:\n{error_msg}")
        for filename in artifacts:
            result_paths[filename] = output_path / filename
        return result_paths

    output_path.mkdir(parents=True, exist_ok=True)
    for filename, content in artifacts.items():
        file_path = output_path / filename
        file_path.write_text(content, encoding="utf-8")
        result_paths[filename] = file_path

    return result_paths


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for OpenAPI code generation."""
    parser = argparse.ArgumentParser(
        prog="p2p_api.codegen",
        description="Generate OpenAPI 3.1 specification, TypeScript types, and Python client.",
    )
    parser.add_argument(
        "--out-dir",
        "-o",
        type=str,
        default="_apps/api/generated",
        help="Target directory to write generated files (default: _apps/api/generated)",
    )
    parser.add_argument(
        "--format",
        "-f",
        choices=["all", "json", "ts", "py"],
        default="all",
        help="Artifact format to generate (default: all)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify generated files match current API routes without writing (CI drift check)",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print selected format to stdout instead of saving to disk",
    )

    args = parser.parse_args(argv)
    spec = get_openapi_spec()

    if args.stdout:
        if args.format == "json":
            print(json.dumps(spec, indent=2))
        elif args.format == "ts":
            print(generate_typescript_declarations(spec))
        elif args.format == "py":
            print(generate_python_client(spec))
        else:
            print(json.dumps(spec, indent=2))
        return 0

    gen_json = args.format in ("all", "json")
    gen_ts = args.format in ("all", "ts")
    gen_py = args.format in ("all", "py")

    try:
        paths = export_artifacts(
            out_dir=args.out_dir,
            spec=spec,
            generate_json=gen_json,
            generate_ts=gen_ts,
            generate_py=gen_py,
            check_only=args.check,
        )
        if args.check:
            print("OpenAPI codegen check: all artifacts are up to date.")
        else:
            for name, path in paths.items():
                print(f"Generated {name} -> {path}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
