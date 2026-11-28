"""Tests for OpenAPI specification and client/types code generation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from p2p_api.codegen import (
    export_artifacts,
    generate_python_client,
    generate_typescript_declarations,
    get_openapi_spec,
    main,
)
from p2p_api.main import create_app


def test_get_openapi_spec_structure() -> None:
    app = create_app()
    spec = get_openapi_spec(app)

    assert spec["openapi"].startswith("3.")
    assert spec["info"]["title"] == "P2P Processing Platform API"
    assert spec["info"]["version"] == "0.1.0"

    # Security schemes
    components = spec.get("components", {})
    security_schemes = components.get("securitySchemes", {})
    assert "MerchantApiKey" in security_schemes
    assert "MerchantHmacSignature" in security_schemes
    assert "TraderKey" in security_schemes
    assert "AdminKey" in security_schemes

    # Tags metadata
    tags = {t["name"] for t in spec.get("tags", [])}
    assert {"orders", "merchant-portal", "trader", "admin", "health"}.issubset(tags)

    # Routes / paths
    paths = spec.get("paths", {})
    assert "/v1/orders/create" in paths
    assert "/v1/merchant/profile" in paths
    assert "/v1/trader/shift" in paths
    assert "/v1/admin/disputes" in paths
    assert "/health/live" in paths
    assert "/health/ready" in paths


def test_generate_typescript_declarations() -> None:
    spec = get_openapi_spec()
    ts_code = generate_typescript_declarations(spec)

    assert "export type AccountType" in ts_code
    assert "export type DisputeVerdict" in ts_code
    assert "export interface CreateOrderResponse" in ts_code
    assert "export interface MerchantProfileResponse" in ts_code
    assert "export interface ApiEndpoints" in ts_code
    assert '"POST /v1/orders/create": {' in ts_code
    assert '"GET /v1/merchant/profile": {' in ts_code


def test_generate_python_client() -> None:
    spec = get_openapi_spec()
    py_code = generate_python_client(spec)

    assert "class P2PApiClient:" in py_code
    assert "async def create_order(" in py_code
    assert "async def get_order(" in py_code
    assert "async def get_merchant_profile(" in py_code
    assert "async def toggle_trader_shift(" in py_code
    assert "async def get_order_pool(" in py_code
    assert "async def accept_order(" in py_code
    assert "async def set_maintenance_mode(" in py_code

    # Verify that the generated code is syntactically valid Python
    compiled = compile(py_code, "<generated client>", "exec")
    assert compiled is not None


def test_export_artifacts_and_drift_detection(tmp_path: Path) -> None:
    # 1. Normal export to directory
    paths = export_artifacts(out_dir=tmp_path)
    assert len(paths) == 3
    assert (tmp_path / "openapi.json").exists()
    assert (tmp_path / "types.ts").exists()
    assert (tmp_path / "client.py").exists()

    # Validate JSON payload
    with (tmp_path / "openapi.json").open("r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["info"]["title"] == "P2P Processing Platform API"

    # 2. Check mode passes when up to date
    check_paths = export_artifacts(out_dir=tmp_path, check_only=True)
    assert len(check_paths) == 3

    # 3. Modify openapi.json to simulate schema drift
    (tmp_path / "openapi.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="OpenAPI codegen drift detected"):
        export_artifacts(out_dir=tmp_path, check_only=True)


def test_cli_execution_modes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. CLI generation to directory
    exit_code = main(["--out-dir", str(tmp_path)])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Generated openapi.json" in captured.out

    # 2. CLI check mode
    check_code = main(["--out-dir", str(tmp_path), "--check"])
    assert check_code == 0
    captured_check = capsys.readouterr()
    assert "all artifacts are up to date" in captured_check.out

    # 3. CLI stdout mode
    stdout_code = main(["--format", "json", "--stdout"])
    assert stdout_code == 0
    captured_stdout = capsys.readouterr()
    assert '"title": "P2P Processing Platform API"' in captured_stdout.out
