"""Zero-dependency Python SDK for MCP Capability Capsules, Wave DAGs, Claim-Check Handles, and Schema Purity Linting."""

from .capsules import (
    DEFAULT_MAX_SLICE_TOKENS,
    EFFECT_CLASSES,
    classify_tool_effect,
    compact_tool_signature,
    compile_capsule,
    estimate_tokens,
    slice_skill_markdown,
)
from .claim_check import (
    DEFAULT_THRESHOLD_BYTES,
    HANDLE_URI_PREFIX,
    ClaimCheckVault,
    extract_dot_path,
)
from .dag import (
    ContractValidationError,
    DagCycleError,
    DagExecutionError,
    build_topological_waves,
    execute_wave_dag,
    resolve_bindings,
)
from .linter import audit_tool_schema

__version__ = "1.1.0"

__all__ = [
    "__version__",
    "DEFAULT_MAX_SLICE_TOKENS",
    "DEFAULT_THRESHOLD_BYTES",
    "HANDLE_URI_PREFIX",
    "EFFECT_CLASSES",
    "estimate_tokens",
    "slice_skill_markdown",
    "classify_tool_effect",
    "compact_tool_signature",
    "compile_capsule",
    "ClaimCheckVault",
    "extract_dot_path",
    "DagCycleError",
    "ContractValidationError",
    "DagExecutionError",
    "build_topological_waves",
    "resolve_bindings",
    "execute_wave_dag",
    "audit_tool_schema",
]
