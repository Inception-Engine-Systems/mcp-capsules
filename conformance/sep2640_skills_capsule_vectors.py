"""Conformance vectors for SEP-2640 AST Skills Capsule Slicing & Signature Compression."""

from __future__ import annotations

from typing import Any

from mcp_capsules import compile_capsule, estimate_tokens

SAMPLE_SKILL_MD = """---
name: release-shipper
description: Compile and verify release artifacts cleanly.
---

# Release Shipper

## Deployment Verification
Verify checksums, run smoke tests, and inspect telemetry health before promoting to production.

## Rollback Procedure
Revert the active deployment pointer to the previous immutable digest and verify readiness checks.
"""

SAMPLE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_release_status",
        "description": "Read current release rollout status for a service.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "service": {"type": "string", "description": "Target service name"},
                "env": {"type": "string", "enum": ["staging", "production"]},
            },
            "required": ["service", "env"],
        },
    },
    {
        "name": "deploy_release",
        "description": "Deploy an immutable build artifact to an environment.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "service": {"type": "string", "description": "Target service name"},
                "digest": {"type": "string", "description": "SHA-256 artifact digest"},
                "env": {"type": "string", "enum": ["staging", "production"]},
            },
            "required": ["service", "digest", "env"],
        },
    },
]

SEP2640_SKILLS_CAPSULE_VECTORS: list[dict[str, Any]] = [
    {
        "id": "sep2640-capsule-budget-and-effect-tags",
        "intent": "Verify deployment checksums and deploy release artifact to production",
        "skills": [SAMPLE_SKILL_MD],
        "tools": SAMPLE_TOOLS,
        "maxSlices": 3,
        "maxTokensPerSlice": 120,
        "expectedEffects": {
            "get_release_status": "PURE_READ",
            "deploy_release": "EXTERNAL_ACTUATION",
        },
    }
]


def verify_sep2640_vectors() -> dict[str, Any]:
    """Execute all SEP-2640 Skills Capsule conformance vectors and return structured results."""
    results: list[dict[str, Any]] = []
    for vec in SEP2640_SKILLS_CAPSULE_VECTORS:
        capsule = compile_capsule(
            intent=vec["intent"],
            skills=vec["skills"],
            tools=vec["tools"],
            max_slices=int(vec["maxSlices"]),
            max_tokens_per_slice=int(vec["maxTokensPerSlice"]),
        )
        slices = capsule.get("slices") or []
        sigs = capsule.get("tools") or []
        within_budget = all(
            estimate_tokens(str(s.get("content") or "")) <= int(vec["maxTokensPerSlice"]) + 10
            for s in slices
        )
        effects_map = {s["name"]: s["effectClass"] for s in sigs}
        effects_ok = all(effects_map.get(k) == v for k, v in vec["expectedEffects"].items())
        compression_ok = float(capsule["metrics"]["tokenSavingsPct"]) > 0.0
        passed = bool(slices) and within_budget and effects_ok and compression_ok
        results.append(
            {
                "id": vec["id"],
                "passed": passed,
                "sliceCount": len(slices),
                "tokenSavingsPct": capsule["metrics"]["tokenSavingsPct"],
                "effects": effects_map,
            }
        )

    return {
        "spec": "SEP-2640",
        "passed": all(r["passed"] for r in results),
        "total": len(results),
        "results": results,
    }
