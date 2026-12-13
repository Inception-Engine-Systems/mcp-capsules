import assert from "node:assert/strict";
import test from "node:test";

import {
  ClaimCheckStore,
  DagCycleError,
  auditToolSchema,
  buildTopologicalWaves,
  compactToolSignature,
  compileCapsule,
  executeWaveDag,
  sliceSkillMarkdown,
} from "../src/index.mjs";

const SAMPLE_TOOLS = [
  {
    name: "list_deployments",
    description: "Returns paginated deployment records and environment status metadata for a service.",
    annotations: {
      readOnlyHint: true,
      idempotentHint: true,
      destructiveHint: false,
      openWorldHint: false,
    },
    outputSchema: {
      type: "object",
      properties: { items: { type: "array" } },
    },
    inputSchema: {
      type: "object",
      properties: {
        serviceName: {
          type: "string",
          description: "Canonical service identifier registered in the deployment catalog.",
        },
        environment: {
          type: "string",
          enum: ["dev", "staging", "production"],
          description: "Target runtime environment to filter deployment records.",
        },
        limit: {
          type: "integer",
          description: "Maximum number of deployment records to return per page.",
        },
      },
      required: ["serviceName", "environment"],
    },
  },
  {
    name: "deploy_release",
    description: "Deploys an immutable artifact digest to the target environment and returns releaseId.",
    annotations: {
      readOnlyHint: false,
      idempotentHint: false,
      destructiveHint: false,
      openWorldHint: true,
    },
    outputSchema: {
      type: "object",
      properties: { releaseId: { type: "string" } },
    },
    inputSchema: {
      type: "object",
      properties: {
        serviceName: { type: "string", description: "Canonical service identifier." },
        digest: { type: "string", description: "Immutable SHA-256 build artifact digest." },
        environment: {
          type: "string",
          enum: ["staging", "production"],
          description: "Deployment environment target.",
        },
      },
      required: ["serviceName", "digest", "environment"],
    },
  },
];

test("sliceSkillMarkdown preserves fences and enforces token cap", () => {
  const longSection = Array.from({ length: 100 }, () => "verify checksum and deployment health").join(" ");
  const md = `---
name: release-ops
description: Staged rollout workflow.
---

## Pre-Flight
\`\`\`bash
# comment inside fence should not split section
echo "ok"
\`\`\`

## Rollout
${longSection}
`;
  const sliced = sliceSkillMarkdown(md, { maxTokens: 160 });
  assert.equal(sliced.skillId, "release-ops");
  assert.equal(sliced.sliceCount, 2);
  assert.ok(sliced.slices.every((s) => s.tokens <= 160));
  assert.ok(sliced.slices[0].content.includes("# comment inside fence"));
});

test("compileCapsule compacts schemas by >70%", () => {
  const capsule = compileCapsule({
    intent: "list deployments and deploy release",
    skills: ["## Deploy\nRun deploy_release cleanly."],
    tools: SAMPLE_TOOLS,
  });
  assert.ok(capsule.capsuleId.startsWith("cap_"));
  assert.ok(capsule.metrics.tokenSavingsPct > 70);
  const sig = compactToolSignature(SAMPLE_TOOLS[0]);
  assert.ok(sig.includes('environment: "dev"|"staging"|"production"'));
  assert.ok(sig.includes("/* PURE_READ */"));
});

test("ClaimCheckStore spills payloads >4096 bytes and slices arrays", () => {
  const store = new ClaimCheckStore(4096);
  assert.deepEqual(store.spillIfNeeded({ ok: true }), { ok: true });

  const large = {
    records: Array.from({ length: 60 }, (_, idx) => ({ id: idx, data: "a".repeat(120) })),
    meta: { source: "registry" },
  };
  const envelope = store.spillIfNeeded(large);
  assert.equal(envelope._claimCheck, true);
  assert.ok(envelope.uri.startsWith("mcp3://handle/"));
  assert.ok(envelope.bytes > 4096);

  const page = store.readSlice(envelope.uri, { path: "records", offset: 15, limit: 5 });
  assert.equal(page.total, 60);
  assert.equal(page.items.length, 5);
  assert.equal(page.items[0].id, 15);
  assert.equal(store.resolve(`${envelope.uri}#meta.source`), "registry");
});

test("executeWaveDag runs Promise.all waves, zero-copy refs, memoization, and Saga rollback", async () => {
  const waves = buildTopologicalWaves([
    { id: "a", toolName: "t1", arguments: {} },
    { id: "b", toolName: "t2", arguments: { v: "$node.a.val" } },
    { id: "c", toolName: "t3", arguments: { v: "$node.a.val" } },
    { id: "d", toolName: "t4", arguments: { b: "$node.b.v", c: "$node.c.v" } },
  ]);
  assert.deepEqual(
    waves.map((w) => w.map((n) => n.id)),
    [["a"], ["b", "c"], ["d"]]
  );

  assert.throws(
    () =>
      buildTopologicalWaves([
        { id: "x", toolName: "t1", arguments: { y: "$node.y.v" } },
        { id: "y", toolName: "t2", arguments: { x: "$node.x.v" } },
      ]),
    DagCycleError
  );

  const store = new ClaimCheckStore(512);
  const memoCache = new Map();
  let callCount = 0;

  const runner = async (toolName, args) => {
    callCount += 1;
    if (toolName === "reserve_ip") return { ip: "203.0.113.20", reservationId: "res_10" };
    if (toolName === "attach_disk") return { diskId: "dsk_4", ip: args.ip };
    if (toolName === "verify_probe") return { ready: true }; // missing certificateId
    return { ok: true, args };
  };

  const rollbackResult = await executeWaveDag({
    claimCheck: store,
    memoCache,
    nodes: [
      {
        id: "ip",
        toolName: "reserve_ip",
        readOnly: true,
        arguments: {},
        compensate: { toolName: "release_ip", arguments: { reservationId: "$result.reservationId" } },
      },
      {
        id: "disk",
        toolName: "attach_disk",
        arguments: { ip: "$node.ip.ip" },
        compensate: { toolName: "detach_disk", arguments: { diskId: "$result.diskId" } },
      },
      {
        id: "probe",
        toolName: "verify_probe",
        dependsOn: ["disk"],
        arguments: {},
        expectedFields: ["certificateId"],
      },
    ],
    runner,
  });

  assert.equal(rollbackResult.status, "rolled_back");
  assert.equal(rollbackResult.failedNode, "probe");
  assert.deepEqual(
    rollbackResult.rollback.map((r) => r.toolName),
    ["detach_disk", "release_ip"]
  );
  assert.equal(callCount, 5);
});

test("auditToolSchema scores clean vs impure schemas", () => {
  const pure = auditToolSchema(SAMPLE_TOOLS[0]);
  assert.equal(pure.score, 100);
  assert.equal(pure.grade, "A+");
  assert.equal(pure.passed, true);

  const impure = auditToolSchema({
    name: "orchestrate_all",
    description: "Does everything",
    inputSchema: {
      type: "object",
      properties: {
        apiKey: { type: "string" },
        action: { type: "string", enum: Array.from({ length: 10 }, (_, i) => `op_${i}`) },
      },
    },
  });
  assert.ok(impure.score < 60);
  assert.equal(impure.passed, false);
});
