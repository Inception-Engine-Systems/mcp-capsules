"""Deterministic Kahn parallel-wave DAG scheduler and compensating Saga executor."""

from __future__ import annotations

import collections
from concurrent.futures import ThreadPoolExecutor
import hashlib
import inspect
import json
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .claim_check import ClaimCheckVault, extract_dot_path

_NODE_REF_EXACT_RE = re.compile(r"^\$node\.([A-Za-z0-9_-]+)(?:\.(.+))?$")
_HANDLE_REF_EXACT_RE = re.compile(r"^\$handle:(mcp3://handle/[0-9a-fA-F]+)(?:#(.+))?$")
_INPUT_REF_EXACT_RE = re.compile(r"^\$input\.(.+)$")
_RESULT_REF_EXACT_RE = re.compile(r"^\$result(?:\.(.+))?$")

_NODE_REF_SCAN_RE = re.compile(r"\$node\.([A-Za-z0-9_-]+)")
_INTERP_TOKEN_RE = re.compile(
    r"(\$(?:node\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_.\[\]-]+)?|handle:mcp3://handle/[0-9a-fA-F]+(?:#[A-Za-z0-9_.\[\]-]+)?|input\.[A-Za-z0-9_.\[\]-]+|result(?:\.[A-Za-z0-9_.\[\]-]+)?))"
)


class DagCycleError(ValueError):
    """Raised when a DAG contains a cycle, duplicate node ID, or missing dependency."""


class ContractValidationError(RuntimeError):
    """Raised when a node output fails its expectedFields contract."""


class DagExecutionError(RuntimeError):
    """Raised when an unrecoverable execution error occurs outside handled Saga mode."""


def _collect_node_dependencies(value: Any, found: Set[str]) -> None:
    if isinstance(value, str):
        for match in _NODE_REF_SCAN_RE.finditer(value):
            found.add(match.group(1))
    elif isinstance(value, list):
        for item in value:
            _collect_node_dependencies(item, found)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_node_dependencies(item, found)


def build_topological_waves(nodes: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Partition DAG nodes into deterministic parallel execution waves via Kahn's algorithm."""
    if not nodes:
        return []

    by_id: Dict[str, Dict[str, Any]] = {}
    for node in nodes:
        nid = str(node.get("id") or "").strip()
        if not nid:
            raise DagCycleError("Every DAG node must declare a non-empty 'id'")
        if nid in by_id:
            raise DagCycleError(f"Duplicate DAG node id: '{nid}'")
        by_id[nid] = dict(node)

    deps_map: Dict[str, Set[str]] = {}
    dependents: Dict[str, Set[str]] = collections.defaultdict(set)
    in_degree: Dict[str, int] = {}

    for nid, node in by_id.items():
        explicit = set(node.get("dependsOn") or [])
        inferred: Set[str] = set()
        _collect_node_dependencies(node.get("arguments") or {}, inferred)
        all_deps = explicit | inferred
        for dep in all_deps:
            if dep == nid:
                raise DagCycleError(f"Node '{nid}' cannot depend on itself")
            if dep not in by_id:
                raise DagCycleError(f"Node '{nid}' references unknown dependency '{dep}'")
            dependents[dep].add(nid)
        deps_map[nid] = all_deps
        in_degree[nid] = len(all_deps)

    ready = sorted(nid for nid, deg in in_degree.items() if deg == 0)
    waves: List[List[Dict[str, Any]]] = []
    visited = 0

    while ready:
        wave_ids = list(ready)
        waves.append([by_id[nid] for nid in wave_ids])
        visited += len(wave_ids)
        next_ready: List[str] = []
        for nid in wave_ids:
            for child in dependents[nid]:
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    next_ready.append(child)
        ready = sorted(next_ready)

    if visited != len(by_id):
        unresolved = sorted(nid for nid, deg in in_degree.items() if deg > 0)
        raise DagCycleError(f"Cycle detected involving DAG nodes: {', '.join(unresolved)}")

    return waves


def _resolve_single_token(
    token: str,
    node_outputs: Dict[str, Any],
    inputs: Dict[str, Any],
    claim_check: Optional[ClaimCheckVault],
    current_result: Any,
) -> Any:
    m_node = _NODE_REF_EXACT_RE.match(token)
    if m_node:
        step_id, sub_path = m_node.group(1), m_node.group(2)
        if step_id not in node_outputs:
            raise KeyError(f"Referenced node output '{step_id}' is unavailable")
        base = node_outputs[step_id]
        if isinstance(base, dict) and base.get("_claimCheck") is True and claim_check is not None:
            base = claim_check.resolve(base["uri"])
        return extract_dot_path(base, sub_path) if sub_path else base

    m_handle = _HANDLE_REF_EXACT_RE.match(token)
    if m_handle:
        if claim_check is None:
            raise RuntimeError("ClaimCheckVault is required to resolve $handle references")
        return claim_check.resolve(m_handle.group(1), path=m_handle.group(2))

    m_input = _INPUT_REF_EXACT_RE.match(token)
    if m_input:
        return extract_dot_path(inputs, m_input.group(1))

    m_res = _RESULT_REF_EXACT_RE.match(token)
    if m_res:
        sub_path = m_res.group(1)
        return extract_dot_path(current_result, sub_path) if sub_path else current_result

    return token


def resolve_bindings(
    value: Any,
    node_outputs: Dict[str, Any],
    inputs: Optional[Dict[str, Any]] = None,
    claim_check: Optional[ClaimCheckVault] = None,
    current_result: Any = None,
) -> Any:
    """Resolve $node, $handle, $input, and $result references without mutating native types."""
    inp = inputs or {}
    if isinstance(value, str):
        stripped = value.strip()
        if (
            _NODE_REF_EXACT_RE.match(stripped)
            or _HANDLE_REF_EXACT_RE.match(stripped)
            or _INPUT_REF_EXACT_RE.match(stripped)
            or _RESULT_REF_EXACT_RE.match(stripped)
        ):
            return _resolve_single_token(stripped, node_outputs, inp, claim_check, current_result)

        if "$" in value:
            def _replace(match: re.Match[str]) -> str:
                resolved = _resolve_single_token(
                    match.group(1), node_outputs, inp, claim_check, current_result
                )
                if isinstance(resolved, (dict, list)):
                    return json.dumps(resolved, ensure_ascii=False)
                return str(resolved)

            return _INTERP_TOKEN_RE.sub(_replace, value)
        return value

    if isinstance(value, list):
        return [resolve_bindings(item, node_outputs, inp, claim_check, current_result) for item in value]

    if isinstance(value, dict):
        return {
            k: resolve_bindings(v, node_outputs, inp, claim_check, current_result)
            for k, v in value.items()
        }

    return value


def _validate_expected_fields(node_id: str, result: Any, expected_fields: Sequence[str]) -> None:
    if not expected_fields:
        return
    if not isinstance(result, dict):
        raise ContractValidationError(
            f"Node '{node_id}' expected object result with fields {list(expected_fields)}, got {type(result).__name__}"
        )
    for field_path in expected_fields:
        try:
            val = extract_dot_path(result, field_path)
        except (KeyError, IndexError) as exc:
            raise ContractValidationError(
                f"Node '{node_id}' missing expected field '{field_path}'"
            ) from exc
        if val is None:
            raise ContractValidationError(
                f"Node '{node_id}' field '{field_path}' resolved to None"
            )


def _memo_key(tool_name: str, arguments: Dict[str, Any]) -> str:
    payload = json.dumps({"tool": tool_name, "args": arguments}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def execute_wave_dag(
    nodes: Sequence[Dict[str, Any]],
    runner: Callable[[str, Dict[str, Any]], Any],
    inputs: Optional[Dict[str, Any]] = None,
    claim_check: Optional[ClaimCheckVault] = None,
    memo_cache: Optional[Dict[str, Any]] = None,
    parallel: bool = True,
) -> Dict[str, Any]:
    """Execute a DAG in Kahn parallel waves with memoization, contract checks, and Saga rollback."""
    waves = build_topological_waves(nodes)
    vault = claim_check if claim_check is not None else ClaimCheckVault()
    memo = memo_cache if memo_cache is not None else {}
    inp = dict(inputs or {})

    raw_outputs: Dict[str, Any] = {}
    exposed_outputs: Dict[str, Any] = {}
    traces: List[Dict[str, Any]] = []
    completed_compensations: List[Tuple[str, Dict[str, Any], Any]] = []

    def _run_node(node: Dict[str, Any], wave_index: int) -> Tuple[str, Any, Any, bool]:
        nid = str(node["id"])
        tool_name = str(node["toolName"])
        resolved_args = resolve_bindings(
            node.get("arguments") or {}, raw_outputs, inp, vault
        )
        is_read_only = bool(node.get("readOnly", False))
        mkey = _memo_key(tool_name, resolved_args) if is_read_only else None

        memo_hit = False
        if mkey is not None and mkey in memo:
            raw_res = memo[mkey]
            memo_hit = True
        else:
            raw_res = runner(tool_name, resolved_args)
            if inspect.isawaitable(raw_res):
                raise DagExecutionError(
                    "Async runner passed to synchronous execute_wave_dag; use a sync runner or await wrapper"
                )
            if mkey is not None:
                memo[mkey] = raw_res

        expected = node.get("expectedFields") or node.get("expected_fields") or []
        _validate_expected_fields(nid, raw_res, expected)
        spilled = vault.spill_if_needed(raw_res)
        return nid, raw_res, spilled, memo_hit

    for wave_idx, wave_nodes in enumerate(waves):
        wave_errors: List[Tuple[str, Exception]] = []
        wave_results: List[Tuple[Dict[str, Any], Any, Any, bool]] = []

        if parallel and len(wave_nodes) > 1:
            with ThreadPoolExecutor(max_workers=min(8, len(wave_nodes))) as pool:
                future_map = {
                    pool.submit(_run_node, node, wave_idx): node for node in wave_nodes
                }
                for node in wave_nodes:
                    fut = next(f for f, n in future_map.items() if n is node)
                    try:
                        _, raw_res, spilled, memo_hit = fut.result()
                        wave_results.append((node, raw_res, spilled, memo_hit))
                    except Exception as exc:  # noqa: BLE001
                        wave_errors.append((str(node["id"]), exc))
        else:
            for node in wave_nodes:
                try:
                    _, raw_res, spilled, memo_hit = _run_node(node, wave_idx)
                    wave_results.append((node, raw_res, spilled, memo_hit))
                except Exception as exc:  # noqa: BLE001
                    wave_errors.append((str(node["id"]), exc))
                    break

        for node, raw_res, spilled, memo_hit in wave_results:
            nid = str(node["id"])
            raw_outputs[nid] = raw_res
            exposed_outputs[nid] = spilled
            traces.append(
                {
                    "nodeId": nid,
                    "toolName": node["toolName"],
                    "wave": wave_idx,
                    "memoHit": memo_hit,
                    "spilled": isinstance(spilled, dict) and spilled.get("_claimCheck") is True,
                }
            )
            if isinstance(node.get("compensate"), dict):
                completed_compensations.append((nid, node["compensate"], raw_res))

        if wave_errors:
            failed_id, failed_exc = wave_errors[0]
            rollback_log: List[Dict[str, Any]] = []
            for comp_nid, comp_spec, comp_raw_res in reversed(completed_compensations):
                comp_tool = str(comp_spec.get("toolName") or "")
                comp_args = resolve_bindings(
                    comp_spec.get("arguments") or {},
                    raw_outputs,
                    inp,
                    vault,
                    current_result=comp_raw_res,
                )
                try:
                    comp_out = runner(comp_tool, comp_args)
                    rollback_log.append(
                        {
                            "nodeId": comp_nid,
                            "toolName": comp_tool,
                            "status": "compensated",
                            "result": comp_out,
                        }
                    )
                except Exception as comp_exc:  # noqa: BLE001
                    rollback_log.append(
                        {
                            "nodeId": comp_nid,
                            "toolName": comp_tool,
                            "status": "compensation_failed",
                            "error": str(comp_exc),
                        }
                    )

            return {
                "status": "rolled_back",
                "extension": "systems.inceptionengine/wave-dag",
                "waves": [[n["id"] for n in w] for w in waves],
                "results": exposed_outputs,
                "traces": traces,
                "failedNode": failed_id,
                "error": str(failed_exc),
                "rollback": rollback_log,
            }

    return {
        "status": "completed",
        "extension": "systems.inceptionengine/wave-dag",
        "waves": [[n["id"] for n in w] for w in waves],
        "results": exposed_outputs,
        "traces": traces,
        "rollback": [],
    }
