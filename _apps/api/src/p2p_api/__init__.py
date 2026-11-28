"""P2P Processing Platform Backend API."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from p2p_api.codegen import (
        custom_openapi,
        export_artifacts,
        generate_python_client,
        generate_typescript_declarations,
        get_openapi_spec,
    )

__all__ = [
    "custom_openapi",
    "export_artifacts",
    "generate_python_client",
    "generate_typescript_declarations",
    "get_openapi_spec",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        import p2p_api.codegen as codegen

        return getattr(codegen, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
