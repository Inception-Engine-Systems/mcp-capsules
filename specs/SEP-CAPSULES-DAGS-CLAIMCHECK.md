# SEP: Compiled Capability Capsules, Parallel-Wave DAGs, and Claim-Check Handles

- **Status**: Draft Specification (Extensions Track)
- **Namespace**: `systems.inceptionengine/*`
- **Extensions**:
  - `systems.inceptionengine/capsules`
  - `systems.inceptionengine/wave-dag`
  - `systems.inceptionengine/claim-check`
- **Authors**: Justin Aharoni (<https://justinaharoni.com>), Inception Engine Systems (<https://inceptionengine.systems>)
- **Version**: 1.0.0
- **License**: Apache-2.0

---

## 1. Abstract

Traditional Model Context Protocol (MCP) hosts load full JSON Schemas for dozens of tools alongside entire Markdown skill instructions into every conversation turn. This creates severe context bloat, forces multi-turn serial ping-pong for multi-step workflows, duplicates large intermediate payloads across model tokens, and leaves multi-step side effects without transactional recovery.

This Specification Enhancement Proposal (SEP) introduces three composable, backward-compatible MCP protocol extensions under the `systems.inceptionengine/*` namespace:

1. **`systems.inceptionengine/capsules`**: AST-based Markdown skill micro-slicing (`<= 350` tokens per section) paired with compact TypeScript call signatures (~80% smaller than raw JSON Schema) compiled into intent-scoped Capability Capsules.
2. **`systems.inceptionengine/wave-dag`**: Deterministic Kahn topological parallel-wave execution with zero-copy RAM reference wiring (`$node.<id>.<path>`, `$handle:<uri>#<path>`, `$input.<key>`), SHA-256 pure-read memoization, `expected_fields` contract verification, and reverse-topological Saga compensating rollbacks.
3. **`systems.inceptionengine/claim-check`**: Transparent content-addressed spilling of payloads exceeding `4,096` bytes to `mcp3://handle/<sha256>` handles with dot-path projection and bounded pagination.

---

## 2. Capability Negotiation

Servers and routers advertising these extensions include them in `capabilities.experimental` (or `capabilities.extensions`) during MCP `initialize`:

```json
{
  "capabilities": {
    "extensions": {
      "systems.inceptionengine/capsules": {
        "version": "1.0.0",
        "maxSliceTokens": 350,
        "signatureFormat": "typescript-compact-v1"
      },
      "systems.inceptionengine/wave-dag": {
        "version": "1.0.0",
        "supportsSagaRollback": true,
        "supportsPureReadMemo": true,
        "bindings": ["$node", "$handle", "$input"]
      },
      "systems.inceptionengine/claim-check": {
        "version": "1.0.0",
        "thresholdBytes": 4096,
        "uriScheme": "mcp3://handle/"
      }
    }
  }
}
```

---

## 3. Extension 1: `systems.inceptionengine/capsules`

### 3.1 AST Markdown Micro-Slicer

Skill files (`SKILL.md`) are parsed at heading boundaries (`#`, `##`, `###`) while respecting fenced code blocks so code fences are never split mid-block. Each section is:

1. Assigned a deterministic URI: `skill://<skillId>#<slug>`.
2. Bounded to `<= 350` estimated tokens (`ceil(chars / 4)`), preserving intact code fences on truncation.
3. Indexed with extracted keywords and referenced tool names so only intent-relevant slices enter context.

### 3.2 Compact TypeScript Call Signature Compiler

Verbose JSON Schema objects are compiled into single-line TypeScript call signatures:

```ts
deploy_release({env: "staging"|"production", service: string, dryRun?: boolean}) /* EXTERNAL_ACTUATION */
```

Required parameters appear first (alphabetically), followed by optional parameters (`?`), with enums inlined up to 6 variants and parameters capped cleanly with overflow counts. Each signature carries an explicit effect annotation from a 5-class lattice:

- `PURE_READ`
- `EPHEMERAL_STAGE`
- `IDEMPOTENT_WRITE`
- `STATEFUL_MUTATION`
- `EXTERNAL_ACTUATION`

### 3.3 Capsule Wire Shape

```json
{
  "intent": "deploy staging service and verify health",
  "capsuleId": "cap_8f31c29a",
  "slices": [
    {
      "uri": "skill://release-ops#staging-deploy",
      "heading": "Staging Deploy",
      "tokens": 118,
      "content": "..."
    }
  ],
  "tools": [
    {
      "name": "deploy_release",
      "effectClass": "EXTERNAL_ACTUATION",
      "compactSignature": "deploy_release({env: \"staging\"|\"production\", service: string, dryRun?: boolean}) /* EXTERNAL_ACTUATION */",
      "annotations": {
        "readOnlyHint": false,
        "idempotentHint": false,
        "destructiveHint": false,
        "openWorldHint": true
      }
    }
  ],
  "metrics": {
    "rawSchemaTokens": 620,
    "compactSignatureTokens": 92,
    "tokenSavingsPct": 85.16
  }
}
```

---

## 4. Extension 2: `systems.inceptionengine/wave-dag`

### 4.1 Node Schema

Each node in a `WaveDag` declares:

- `id`: Unique string identifier.
- `toolName`: Target MCP tool name.
- `arguments`: JSON object optionally containing zero-copy reference strings.
- `dependsOn` (optional): Explicit upstream node IDs; implicit dependencies are also inferred automatically from `$node.<stepId>.*` references inside `arguments`.
- `readOnly` (optional boolean): Enables SHA-256 pure-read memoization within and across runs sharing a memo cache.
- `expectedFields` (optional `string[]`): Required top-level or dot-path keys on the tool result; missing fields fail the node and trigger Saga rollback.
- `compensate` (optional): `{ "toolName": string, "arguments": object }` invoked during Saga rollback if a downstream node fails. Compensation arguments may bind `$node.<stepId>.<path>`, `$input.<key>`, and `$result.<path>` (referencing the failed node's own completed result).

### 4.2 Zero-Copy Binding Grammar

1. **`$node.<stepId>.<dotPath>`**: Resolves directly from the in-memory result of `<stepId>` without serializing through model context.
2. **`$handle:mcp3://handle/<sha256>#<dotPath>`**: Resolves directly from the Claim-Check Vault in host RAM.
3. **`$input.<key>`**: Resolves from workflow-level input parameters (supports nested dot paths and array indices like `items[0].id`).

Exact-string references preserve native JSON types (objects, arrays, numbers, booleans). Embedded references inside larger strings interpolate cleanly.

### 4.3 Deterministic Kahn Wave Scheduling & Saga Rollback

1. Nodes are partitioned into topological levels (`waves`) via Kahn's algorithm with deterministic lexical ordering inside each wave. Cycles or unknown dependency IDs fail fast before any tool executes.
2. Each wave executes concurrently (`asyncio.gather` / `Promise.all`).
3. Successfully completed nodes with `compensate` handlers are pushed onto an execution log.
4. If any node throws or violates `expectedFields`, execution halts immediately and recorded compensating actions execute in **strict reverse topological completion order**.

---

## 5. Extension 3: `systems.inceptionengine/claim-check`

### 5.1 Spill Threshold & URI Format

When a serialized tool result exceeds `4,096` UTF-8 bytes:

1. The host computes `sha256 = SHA256(canonical_json_bytes)`.
2. The full payload is stored in the host Claim-Check Vault under `mcp3://handle/<sha256>`.
3. The model receives a compact handle envelope (`< 300` bytes) containing the URI, byte size, top-level keys or array length, and a brief structural preview.

### 5.2 Dot-Path Projection & Pagination

Clients inspect large payloads selectively via `read_handle`:

- `uri`: `mcp3://handle/<sha256>`
- `path` (optional): Dot/bracket path such as `records[0].metadata` or `items.results`
- `offset` (default `0`) & `limit` (default `20`): Bounded array slice pagination returning `{ total, offset, limit, items }`.

---

## 6. Host-Orchestration Purity Audit (100-Point Rubric)

To prevent monolithic "mega-tools" and insecure parameter schemas, `mcp-capsules` defines a deterministic 100-point rubric (`audit_tool_schema` / `auditToolSchema`):

| Category | Max Points | Criteria |
| --- | ---: | --- |
| Atomic Primitive Purity | 25 | Single-purpose action; avoids multi-step workflow verbs or mega-enum dispatchers |
| Compact Token Budget | 20 | Raw JSON Schema footprint stays concise (`<= 450` tokens full score) |
| MCP Behavioral Annotations | 20 | Explicit `readOnlyHint`, `idempotentHint`, `destructiveHint`, `openWorldHint` |
| Output Contract Clarity | 15 | Clear description of returned structure or explicit `outputSchema` |
| Secret-Free Schema Hygiene | 20 | Zero raw credential parameter names, private-network defaults, or embedded token literals |
