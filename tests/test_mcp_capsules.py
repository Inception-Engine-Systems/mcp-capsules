"""Comprehensive unit tests for the mcp_capsules Python SDK and CLI."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from mcp_capsules import (
    ClaimCheckVault,
    DagCycleError,
    audit_tool_schema,
    build_topological_waves,
    compact_tool_signature,
    compile_capsule,
    execute_wave_dag,
    slice_skill_markdown,
)
from mcp_capsules.cli import main as cli_main


VERBOSE_TOOLS = [
    {
        "name": "list_deployments",
        "description": "Returns paginated deployment records and environment status metadata for a service.",
        "annotations": {
            "readOnlyHint": True,
            "idempotentHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "outputSchema": {
            "type": "object",
            "properties": {"items": {"type": "array"}},
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "serviceName": {
                    "type": "string",
                    "description": "Canonical service identifier registered in the deployment catalog.",
                },
                "environment": {
                    "type": "string",
                    "enum": ["dev", "staging", "production"],
                    "description": "Target runtime environment to filter deployment records.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of deployment records to return in a single page.",
                },
                "includeCommitMetadata": {
                    "type": "boolean",
                    "description": "When true, include author and commit digest fields in each returned item.",
                },
            },
            "required": ["serviceName", "environment"],
        },
    },
    {
        "name": "deploy_release",
        "description": "Deploys an immutable artifact digest to the specified target environment and returns releaseId.",
        "annotations": {
            "readOnlyHint": False,
            "idempotentHint": False,
            "destructiveHint": False,
            "openWorldHint": True,
        },
        "outputSchema": {
            "type": "object",
            "properties": {"releaseId": {"type": "string"}},
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "serviceName": {
                    "type": "string",
                    "description": "Canonical service identifier to deploy.",
                },
                "digest": {
                    "type": "string",
                    "description": "Immutable SHA-256 artifact digest produced by the build pipeline.",
                },
                "environment": {
                    "type": "string",
                    "enum": ["staging", "production"],
                    "description": "Deployment target environment.",
                },
                "dryRun": {
                    "type": "boolean",
                    "description": "Validate rollout plan without modifying live traffic weights.",
                },
            },
            "required": ["serviceName", "digest", "environment"],
        },
    },
]


class TestCapsules(unittest.TestCase):
    def test_ast_slicing_respects_code_fences_and_token_budget(self) -> None:
        long_para = " ".join(["deployment verification checklist item"] * 120)
        skill_md = f"""---
name: release-ops
description: Staged deployments and health verification.
---

## Pre-Flight Checks
Verify artifact digests before touching production.

```json
{{
  "# not-a-heading": true,
  "mode": "strict"
}}
```

## Rollout Procedure
{long_para}
"""
        res = slice_skill_markdown(skill_md, max_tokens=180)
        self.assertEqual(res["skillId"], "release-ops")
        self.assertEqual(res["sliceCount"], 2)
        self.assertTrue(all(s["tokens"] <= 180 for s in res["slices"]))
        self.assertIn("# not-a-heading", res["slices"][0]["content"])
        self.assertEqual(res["slices"][0]["uri"], "skill://release-ops#pre-flight-checks")

    def test_compile_capsule_achieves_high_compression(self) -> None:
        skill_md = """---
name: release-ops
description: Safe staged deployments.
---

## Deploy Artifact
Use deploy_release with an immutable digest.
"""
        capsule = compile_capsule(
            intent="list deployments and deploy release",
            skills=[skill_md],
            tools=VERBOSE_TOOLS,
        )
        self.assertTrue(capsule["capsuleId"].startswith("cap_"))
        self.assertGreater(capsule["metrics"]["tokenSavingsPct"], 70.0)
        sig = compact_tool_signature(VERBOSE_TOOLS[0])
        self.assertIn('environment: "dev"|"staging"|"production"', sig)
        self.assertIn("/* PURE_READ */", sig)


class TestClaimCheck(unittest.TestCase):
    def test_spill_above_4096_bytes_and_paginate(self) -> None:
        vault = ClaimCheckVault(threshold_bytes=4096)
        small = vault.spill_if_needed({"ok": True})
        self.assertEqual(small, {"ok": True})

        large_payload = {
            "records": [{"id": i, "payload": "x" * 120} for i in range(60)],
            "meta": {"source": "catalog"},
        }
        envelope = vault.spill_if_needed(large_payload)
        self.assertTrue(envelope["_claimCheck"])
        self.assertTrue(envelope["uri"].startswith("mcp3://handle/"))
        self.assertGreater(envelope["bytes"], 4096)

        page = vault.read_slice(envelope["uri"], path="records", offset=10, limit=5)
        self.assertEqual(page["total"], 60)
        self.assertEqual(len(page["items"]), 5)
        self.assertEqual(page["items"][0]["id"], 10)
        self.assertEqual(vault.resolve(f"{envelope['uri']}#meta.source"), "catalog")


class TestWaveDagAndSaga(unittest.TestCase):
    def test_diamond_waves_and_cycle_detection(self) -> None:
        nodes = [
            {"id": "a", "toolName": "t1", "arguments": {}},
            {"id": "b", "toolName": "t2", "arguments": {"x": "$node.a.val"}},
            {"id": "c", "toolName": "t3", "arguments": {"x": "$node.a.val"}},
            {"id": "d", "toolName": "t4", "arguments": {"b": "$node.b.val", "c": "$node.c.val"}},
        ]
        waves = build_topological_waves(nodes)
        self.assertEqual([[n["id"] for n in w] for w in waves], [["a"], ["b", "c"], ["d"]])

        with self.assertRaises(DagCycleError):
            build_topological_waves(
                [
                    {"id": "x", "toolName": "t1", "arguments": {"y": "$node.y.v"}},
                    {"id": "y", "toolName": "t2", "arguments": {"x": "$node.x.v"}},
                ]
            )

    def test_zero_copy_bindings_memo_and_claim_check_integration(self) -> None:
        calls = []
        vault = ClaimCheckVault(threshold_bytes=512)
        seed_handle = vault.put({"region": "us-east", "ports": [8080, 8443]})

        def runner(tool_name: str, args: dict) -> dict:
            calls.append((tool_name, args))
            if tool_name == "fetch_catalog":
                return {"items": [{"id": f"svc-{i}", "blob": "z" * 80} for i in range(15)]}
            if tool_name == "inspect_config":
                return {"port": args["port"], "firstService": args["firstService"]}
            raise AssertionError(f"Unexpected tool {tool_name}")

        memo_cache = {}
        nodes = [
            {"id": "catalog", "toolName": "fetch_catalog", "readOnly": True, "arguments": {}},
            {
                "id": "inspect",
                "toolName": "inspect_config",
                "readOnly": True,
                "arguments": {
                    "port": f"$handle:{seed_handle['uri']}#ports[1]",
                    "firstService": "$node.catalog.items[0].id",
                    "env": "$input.env",
                },
            },
        ]

        res1 = execute_wave_dag(
            nodes, runner=runner, inputs={"env": "staging"}, claim_check=vault, memo_cache=memo_cache
        )
        self.assertEqual(res1["status"], "completed")
        self.assertTrue(res1["results"]["catalog"]["_claimCheck"])
        self.assertEqual(res1["results"]["inspect"]["port"], 8443)
        self.assertEqual(res1["results"]["inspect"]["firstService"], "svc-0")
        self.assertEqual(len(calls), 2)

        res2 = execute_wave_dag(
            nodes, runner=runner, inputs={"env": "staging"}, claim_check=vault, memo_cache=memo_cache
        )
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(t["memoHit"] for t in res2["traces"]))

    def test_saga_reverse_rollback_on_expected_fields_failure(self) -> None:
        executed = []

        def runner(tool_name: str, args: dict) -> dict:
            executed.append((tool_name, args))
            if tool_name == "reserve_ip":
                return {"ip": "203.0.113.10", "reservationId": "res_1"}
            if tool_name == "attach_volume":
                return {"volumeId": "vol_9", "ip": args["ip"]}
            if tool_name == "verify_health":
                return {"healthy": True}  # missing expected 'certificateId'
            return {"released": True, "args": args}

        nodes = [
            {
                "id": "ip",
                "toolName": "reserve_ip",
                "arguments": {},
                "compensate": {
                    "toolName": "release_ip",
                    "arguments": {"reservationId": "$result.reservationId"},
                },
            },
            {
                "id": "vol",
                "toolName": "attach_volume",
                "arguments": {"ip": "$node.ip.ip"},
                "compensate": {
                    "toolName": "detach_volume",
                    "arguments": {"volumeId": "$result.volumeId"},
                },
            },
            {
                "id": "health",
                "toolName": "verify_health",
                "dependsOn": ["vol"],
                "arguments": {},
                "expectedFields": ["certificateId"],
            },
        ]

        res = execute_wave_dag(nodes, runner=runner)
        self.assertEqual(res["status"], "rolled_back")
        self.assertEqual(res["failedNode"], "health")
        self.assertEqual([r["toolName"] for r in res["rollback"]], ["detach_volume", "release_ip"])
        self.assertEqual(res["rollback"][0]["status"], "compensated")
        self.assertEqual(executed[-2:], [("detach_volume", {"volumeId": "vol_9"}), ("release_ip", {"reservationId": "res_1"})])


class TestLinterAndCli(unittest.TestCase):
    def test_linter_scores_pure_vs_impure_schemas(self) -> None:
        pure_report = audit_tool_schema(VERBOSE_TOOLS[0])
        self.assertEqual(pure_report["score"], 100)
        self.assertEqual(pure_report["grade"], "A+")
        self.assertTrue(pure_report["passed"])

        impure_tool = {
            "name": "orchestrate_all",
            "description": "Runs everything",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "apiKey": {"type": "string"},
                    "action": {
                        "type": "string",
                        "enum": [f"op_{i}" for i in range(10)],
                    },
                },
            },
        }
        impure_report = audit_tool_schema(impure_tool)
        self.assertLess(impure_report["score"], 60)
        self.assertFalse(impure_report["passed"])

    def test_cli_lint_and_run_dag(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            tool_path = tmp / "tool.json"
            tool_path.write_text(json.dumps(VERBOSE_TOOLS[0]), encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli_main(["lint", "--file", str(tool_path)]), 0)
            lint_out = json.loads(buf.getvalue())
            self.assertEqual(lint_out["score"], 100)

            dag_path = tmp / "dag.json"
            dag_path.write_text(
                json.dumps(
                    {
                        "inputs": {"service": "web"},
                        "nodes": [
                            {"id": "step1", "toolName": "check_status", "arguments": {"service": "$input.service"}}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                self.assertEqual(cli_main(["run-dag", "--dag", str(dag_path)]), 0)
            dag_out = json.loads(buf2.getvalue())
            self.assertEqual(dag_out["status"], "completed")

            payload_path = tmp / "payload.json"
            payload_path.write_text(
                json.dumps({"records": [{"id": i} for i in range(10)]}),
                encoding="utf-8",
            )
            buf3 = io.StringIO()
            with contextlib.redirect_stdout(buf3):
                self.assertEqual(
                    cli_main(["read-handle", "--file", str(payload_path), "--path", "records", "--offset", "3", "--limit", "2"]),
                    0,
                )
            rh_out = json.loads(buf3.getvalue())
            self.assertEqual(rh_out["total"], 10)
            self.assertEqual(rh_out["items"], [{"id": 3}, {"id": 4}])


if __name__ == "__main__":
    unittest.main()
