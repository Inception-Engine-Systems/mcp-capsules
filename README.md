# mcp-capsules

**Compiled MCP Capability Capsules, Kahn Parallel-Wave Saga DAGs, 4 KB Claim-Check Handles, and 100-Point Schema Purity Linting.**

Zero external dependencies for both **Python 3.10+** and **TypeScript / Node.js 20+**.

- **Specification**: [SEP-CAPSULES-DAGS-CLAIMCHECK.md](specs/SEP-CAPSULES-DAGS-CLAIMCHECK.md) (`systems.inceptionengine/*`)
- **Interactive Workbench**: [https://inception-engine-systems.github.io/mcp-capsules/](https://inception-engine-systems.github.io/mcp-capsules/)
- **Architecture Essay**: [Web Canonical Edition](https://inception-engine-systems.github.io/mcp-capsules/article.html) · [Medium Showcase Article](https://medium.com/@jaharoni/beyond-serial-tool-ping-pong-why-we-built-mcp-capsules-for-compiled-skills-parallel-wave-dags-ee8366fcd93a)
- **Organization**: [Inception Engine Systems](https://github.com/Inception-Engine-Systems) · [inceptionengine.systems](https://inceptionengine.systems)
- **Author**: [Justin Aharoni](https://justinaharoni.com)

---

## Why `mcp-capsules`?

Standard MCP integrations stack full Markdown skill docs and verbose JSON Schemas into every prompt turn, then bounce intermediate payloads back through the LLM between serial tool calls:

| Dimension | Traditional MCP + Full Skills | `mcp-capsules` (`systems.inceptionengine/*`) |
| --- | --- | --- |
| Skill Context | Entire Markdown playbooks loaded upfront | AST-sliced sections (`<= 350` tokens each) matched to intent |
| Tool Schemas | Verbose JSON Schema trees | Compact TypeScript call signatures (**~80% fewer tokens**) |
| Multi-Step Calls | Serial LLM turn per step | Deterministic Kahn parallel-wave DAG (`$node`, `$handle`, `$input`) |
| Failure Recovery | Partial orphaned mutations | Reverse-topological Saga compensating rollback |
| Large Payloads | Truncated or re-tokenized in context | Auto-spill `> 4,096` bytes to `mcp3://handle/<sha256>` with path slicing |
| Schema Governance | Ad-hoc descriptions | 100-point Host-Orchestration Purity Linter |

---

## Architecture

```text
  User Intent + SKILL.md + Tool JSON Schemas
                    │
                    ▼
      ┌───────────────────────────┐
      │  1. Capsule Compiler      │  AST Markdown slicer (<= 350 tok/slice)
      │  capsules.py / index.mjs  │  + Compact TS signatures (~80% savings)
      └─────────────┬─────────────┘
                    │
                    ▼
      ┌───────────────────────────┐
      │  2. Kahn Wave DAG & Saga  │  Parallel waves (asyncio / Promise.all)
      │  dag.py / index.mjs       │  + $node / $handle / $input RAM wiring
      └──────┬─────────────┬──────┘  + Reverse-order Saga rollback on error
             │             │
      <= 4KB │             │ > 4,096 bytes
             ▼             ▼
      Direct Result   ┌───────────────────────────┐
                      │  3. Claim-Check Vault     │  mcp3://handle/<sha256>
                      │  claim_check.py           │  Dot-path & slice reader
                      └───────────────────────────┘
```

---

## Quickstart: Python 3.10+

Install locally in editable mode (zero third-party runtime dependencies):

```bash
pip install -e .
```

### Programmatic API

```python
from mcp_capsules import (
    ClaimCheckVault,
    audit_tool_schema,
    compile_capsule,
    execute_wave_dag,
)

skill_md = """---
name: release-ops
description: Safe staged deployments with verification.
---

## Build Artifact
Compile immutable release bundles before staging.

## Rollout Verification
Verify health checks and record deployment state.
"""

tools = [
    {
        "name": "build_bundle",
        "description": "Returns bundle digest and artifact metadata.",
        "annotations": {"readOnlyHint": False, "idempotentHint": True, "destructiveHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "target": {"type": "string", "enum": ["linux-arm64", "linux-amd64"]},
            },
            "required": ["service", "target"],
        },
    }
]

capsule = compile_capsule("build release bundle", [skill_md], tools)
print(capsule["metrics"]["tokenSavingsPct"])

vault = ClaimCheckVault()

def runner(tool_name, args):
    if tool_name == "build_bundle":
        return {"digest": "sha256:abc123", "sizeBytes": 2048}
    if tool_name == "deploy_release":
        return {"releaseId": "rel_42", "digest": args["digest"]}
    return {"rolledBack": args.get("releaseId")}

result = execute_wave_dag(
    nodes=[
        {"id": "build", "toolName": "build_bundle", "arguments": {"service": "api", "target": "linux-arm64"}},
        {
            "id": "deploy",
            "toolName": "deploy_release",
            "arguments": {"digest": "$node.build.digest"},
            "expectedFields": ["releaseId"],
            "compensate": {"toolName": "rollback_release", "arguments": {"releaseId": "$result.releaseId"}},
        },
    ],
    runner=runner,
    claim_check=vault,
)
print(result["status"], result["waves"])

lint_report = audit_tool_schema(tools[0])
print(lint_report["score"], lint_report["grade"])
```

### CLI

```bash
mcp-capsules lint --file tool.json
mcp-capsules compile --intent "deploy service" --skill SKILL.md --tools tools.json
mcp-capsules run-dag --dag workflow.json
```

---

## Quickstart: TypeScript / Node.js 20+

```javascript
import {
  ClaimCheckStore,
  auditToolSchema,
  compileCapsule,
  executeWaveDag,
} from "@inception-engine-systems/mcp-capsules";

const toolDef = {
  name: "get_artifact_digest",
  description: "Returns SHA-256 digest for a release artifact.",
  annotations: { readOnlyHint: true, idempotentHint: true, destructiveHint: false, openWorldHint: false },
  inputSchema: {
    type: "object",
    properties: { service: { type: "string" }, version: { type: "string" } },
    required: ["service", "version"],
  },
};

const capsule = compileCapsule({
  intent: "verify artifact digest",
  skills: [{ id: "release-ops", markdown: "## Verify\nCheck immutable digest." }],
  tools: [toolDef],
});

console.log(capsule.tools[0].compactSignature);
console.log("Savings:", capsule.metrics.tokenSavingsPct + "%");

const store = new ClaimCheckStore();
const report = auditToolSchema(toolDef);
console.log("Purity Score:", report.score);
```

---

## Benchmarks (Representative 12-Tool MCP Workspace)

| Metric | Raw MCP 2.0 Baseline | `mcp-capsules` v1.0.0 | Delta |
| --- | ---: | ---: | ---: |
| Tool Schema Payload (12 tools) | ~3,420 tokens | ~580 tokens | **-83.0%** |
| Skill Context Loaded per Task | ~2,100 tokens | <= 350 tokens / slice | **-83.3%** |
| 4-Step Diamond Workflow Latency | 4 LLM round-trips | 2 parallel waves (1 call) | **-75% turns** |
| 64 KB Intermediate JSON Payload | ~16,384 tokens | ~55 tokens (`mcp3://handle/...`) | **-99.6%** |

---

## Verification

```bash
# Python test suite
python3 -m unittest discover -s tests -v

# Node.js / TypeScript ESM test suite
node --test tests/mcp-capsules.test.mjs
```

---

## License

Apache License 2.0 — see [LICENSE](LICENSE). Copyright 2026 Inception Engine Systems.
