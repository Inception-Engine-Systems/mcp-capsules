"""Command-line interface for mcp-capsules."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

from .capsules import compile_capsule
from .claim_check import ClaimCheckVault
from .dag import execute_wave_dag
from .linter import audit_tool_schema


def _cmd_lint(args: argparse.Namespace) -> int:
    payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
    tools: List[Dict[str, Any]] = payload if isinstance(payload, list) else [payload]
    reports = [audit_tool_schema(t) for t in tools]
    print(json.dumps(reports[0] if len(reports) == 1 else reports, indent=2))
    return 0 if all(r["passed"] for r in reports) else 1


def _cmd_compile(args: argparse.Namespace) -> int:
    skills = [Path(p).read_text(encoding="utf-8") for p in args.skill]
    tools = json.loads(Path(args.tools).read_text(encoding="utf-8"))
    capsule = compile_capsule(
        intent=args.intent,
        skills=skills,
        tools=tools if isinstance(tools, list) else [tools],
        max_slices=args.max_slices,
        max_tokens_per_slice=args.max_tokens,
    )
    print(json.dumps(capsule, indent=2))
    return 0


def _cmd_run_dag(args: argparse.Namespace) -> int:
    spec = json.loads(Path(args.dag).read_text(encoding="utf-8"))
    nodes = spec.get("nodes", spec) if isinstance(spec, dict) else spec
    inputs = spec.get("inputs", {}) if isinstance(spec, dict) else {}
    mock_responses = spec.get("mockResponses", {}) if isinstance(spec, dict) else {}

    def _dry_runner(tool_name: str, tool_args: Dict[str, Any]) -> Dict[str, Any]:
        if tool_name in mock_responses:
            return mock_responses[tool_name]
        return {"tool": tool_name, "echo": tool_args, "ok": True}

    vault = ClaimCheckVault(threshold_bytes=args.threshold_bytes)
    result = execute_wave_dag(nodes=nodes, runner=_dry_runner, inputs=inputs, claim_check=vault)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "completed" else 1


def _cmd_read_handle(args: argparse.Namespace) -> int:
    payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
    vault = ClaimCheckVault(threshold_bytes=args.threshold_bytes)
    envelope = vault.put(payload)
    sliced = vault.read_slice(
        envelope["uri"],
        path=args.path or None,
        offset=args.offset,
        limit=args.limit,
    )
    print(json.dumps(sliced, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-capsules",
        description="Compile MCP Capability Capsules, run Kahn Wave DAGs, and audit tool schemas.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_lint = sub.add_parser("lint", help="Run the 100-point Host-Orchestration Purity Linter")
    p_lint.add_argument("--file", required=True, help="Path to tool JSON or array of tool JSON objects")
    p_lint.set_defaults(func=_cmd_lint)

    p_comp = sub.add_parser("compile", help="Compile Markdown skills and tool schemas into a capsule")
    p_comp.add_argument("--intent", required=True, help="Task intent string")
    p_comp.add_argument("--skill", action="append", default=[], help="Path to a Markdown skill file")
    p_comp.add_argument("--tools", required=True, help="Path to tools JSON array")
    p_comp.add_argument("--max-slices", type=int, default=6)
    p_comp.add_argument("--max-tokens", type=int, default=350)
    p_comp.set_defaults(func=_cmd_compile)

    p_dag = sub.add_parser("run-dag", help="Execute a Wave DAG JSON definition using mock/dry runner")
    p_dag.add_argument("--dag", required=True, help="Path to DAG workflow JSON file")
    p_dag.add_argument("--threshold-bytes", type=int, default=4096)
    p_dag.set_defaults(func=_cmd_run_dag)

    p_rh = sub.add_parser("read-handle", help="Spill a JSON payload into Claim-Check and read a bounded slice")
    p_rh.add_argument("--file", required=True, help="Path to JSON payload file")
    p_rh.add_argument("--path", default="", help="Optional dot/bracket path projection")
    p_rh.add_argument("--offset", type=int, default=0)
    p_rh.add_argument("--limit", type=int, default=20)
    p_rh.add_argument("--threshold-bytes", type=int, default=4096)
    p_rh.set_defaults(func=_cmd_read_handle)

    return parser


def main(argv: List[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
