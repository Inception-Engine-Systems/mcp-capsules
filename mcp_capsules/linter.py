"""100-Point MCP Host-Orchestration Purity Linter."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from .capsules import compact_tool_signature, estimate_tokens

_MEGA_WORKFLOW_RE = re.compile(
    r"\b(orchestrate|execute_all|run_pipeline|multi_step|batch_everything|god_tool|do_everything)\b",
    re.IGNORECASE,
)
_SECRET_FIELD_RE = re.compile(
    r"(password|passwd|secret|api[_-]?key|private[_-]?key|bearer[_-]?token|access[_-]?token|client[_-]?secret|auth[_-]?token)",
    re.IGNORECASE,
)
_SECRET_LITERAL_RE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer\s+[A-Za-z0-9._-]{20,})",
    re.IGNORECASE,
)
_OUTPUT_CONTRACT_RE = re.compile(
    r"\b(returns?|outputs?|produces?|yields?|emits?|response\s+contains)\b",
    re.IGNORECASE,
)


def _grade(score: int) -> str:
    if score >= 95:
        return "A+"
    if score >= 85:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    return "F"


def audit_tool_schema(tool: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate an MCP tool schema across 5 dimensions summing to 100 points."""
    name = str(tool.get("name") or "")
    description = str(tool.get("description") or "")
    schema = tool.get("inputSchema") or tool.get("parameters") or {}
    if not isinstance(schema, dict):
        schema = {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    annotations = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}

    findings: List[Dict[str, str]] = []

    # 1. Atomic Primitive Purity (25 pts)
    purity_score = 25
    if not name:
        purity_score -= 10
        findings.append({"category": "atomicPrimitivePurity", "message": "Tool is missing a name."})
    if _MEGA_WORKFLOW_RE.search(f"{name} {description}"):
        purity_score -= 15
        findings.append(
            {
                "category": "atomicPrimitivePurity",
                "message": "Tool name or description suggests a multi-step mega-workflow instead of an atomic primitive.",
            }
        )
    for pkey in ("action", "operation", "command", "mode"):
        pspec = props.get(pkey)
        if isinstance(pspec, dict) and isinstance(pspec.get("enum"), list) and len(pspec["enum"]) > 8:
            purity_score -= 10
            findings.append(
                {
                    "category": "atomicPrimitivePurity",
                    "message": f"Dispatcher parameter '{pkey}' has {len(pspec['enum'])} enum branches (> 8); split into dedicated tools.",
                }
            )
            break
    purity_score = max(0, purity_score)

    # 2. Compact Token Budget (20 pts)
    raw_tokens = estimate_tokens(json.dumps(tool, sort_keys=True, ensure_ascii=False))
    if raw_tokens <= 450:
        budget_score = 20
    elif raw_tokens <= 700:
        budget_score = 14
        findings.append(
            {
                "category": "tokenBudget",
                "message": f"Tool schema uses ~{raw_tokens} tokens (> 450 target); trim verbose property prose.",
            }
        )
    elif raw_tokens <= 1000:
        budget_score = 8
        findings.append(
            {
                "category": "tokenBudget",
                "message": f"Tool schema uses ~{raw_tokens} tokens (> 700); consider splitting nested sub-objects.",
            }
        )
    else:
        budget_score = 2
        findings.append(
            {
                "category": "tokenBudget",
                "message": f"Tool schema bloat (~{raw_tokens} tokens > 1000); compile via Capability Capsule.",
            }
        )

    # 3. MCP Behavioral Annotations (20 pts)
    required_hints = ("readOnlyHint", "idempotentHint", "destructiveHint", "openWorldHint")
    ann_score = 0
    missing_hints: List[str] = []
    for hint in required_hints:
        if isinstance(annotations.get(hint), bool):
            ann_score += 5
        else:
            missing_hints.append(hint)
    if missing_hints:
        findings.append(
            {
                "category": "mcpAnnotations",
                "message": f"Missing explicit boolean MCP annotations: {', '.join(missing_hints)}.",
            }
        )

    # 4. Output Contract Clarity (15 pts)
    has_output_schema = isinstance(tool.get("outputSchema"), dict) and bool(tool["outputSchema"])
    has_output_prose = bool(_OUTPUT_CONTRACT_RE.search(description)) and len(description.strip()) >= 20
    if has_output_schema and has_output_prose:
        contract_score = 15
    elif has_output_schema or has_output_prose:
        contract_score = 12 if has_output_prose else 13
    elif len(description.strip()) >= 16:
        contract_score = 7
        findings.append(
            {
                "category": "outputContractClarity",
                "message": "Document what fields or structure the tool returns, or attach an explicit outputSchema.",
            }
        )
    else:
        contract_score = 0
        findings.append(
            {
                "category": "outputContractClarity",
                "message": "Tool lacks both a clear description and an outputSchema contract.",
            }
        )

    # 5. Secret-Free Schema Hygiene (20 pts)
    hygiene_score = 20
    for pkey, pspec in props.items():
        if _SECRET_FIELD_RE.search(pkey):
            hygiene_score -= 10
            findings.append(
                {
                    "category": "secretFreeHygiene",
                    "message": f"Parameter '{pkey}' accepts raw credentials through model tool arguments; inject auth via host context instead.",
                }
            )
        if isinstance(pspec, dict):
            serialized_spec = json.dumps(pspec, ensure_ascii=False)
            if _SECRET_LITERAL_RE.search(serialized_spec):
                hygiene_score -= 15
                findings.append(
                    {
                        "category": "secretFreeHygiene",
                        "message": f"Parameter '{pkey}' contains an embedded token or private key literal.",
                    }
                )
    if _SECRET_LITERAL_RE.search(description):
        hygiene_score -= 15
        findings.append(
            {
                "category": "secretFreeHygiene",
                "message": "Tool description contains an embedded credential or private key literal.",
            }
        )
    hygiene_score = max(0, hygiene_score)

    total_score = purity_score + budget_score + ann_score + contract_score + hygiene_score
    return {
        "toolName": name,
        "score": total_score,
        "maxScore": 100,
        "grade": _grade(total_score),
        "passed": total_score >= 80,
        "rawTokens": raw_tokens,
        "compactSignature": compact_tool_signature(tool),
        "breakdown": {
            "atomicPrimitivePurity": purity_score,
            "tokenBudget": budget_score,
            "mcpAnnotations": ann_score,
            "outputContractClarity": contract_score,
            "secretFreeHygiene": hygiene_score,
        },
        "findings": findings,
    }
