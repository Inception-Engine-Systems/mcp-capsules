import { createHash } from "node:crypto";

export const DEFAULT_MAX_SLICE_TOKENS = 350;
export const DEFAULT_THRESHOLD_BYTES = 4096;
export const HANDLE_URI_PREFIX = "mcp3://handle/";

export const EFFECT_CLASSES = Object.freeze([
  "PURE_READ",
  "EPHEMERAL_STAGE",
  "IDEMPOTENT_WRITE",
  "STATEFUL_MUTATION",
  "EXTERNAL_ACTUATION",
]);

const STOP_WORDS = new Set([
  "a", "an", "the", "and", "or", "but", "is", "are", "was", "were", "to", "for",
  "of", "with", "in", "on", "at", "by", "from", "as", "into", "how", "what", "when",
  "use", "using", "used", "via", "this", "that", "it", "be", "can", "will", "all",
  "any", "only", "not", "if", "per", "your", "our", "make", "run", "get",
]);

const READ_ONLY_PREFIXES = [
  "get_", "list_", "search_", "read_", "query_", "inspect_", "check_", "audit_",
  "preview_", "measure_", "discover_", "status", "fetch_", "view_",
];
const EPHEMERAL_HINTS = [
  "draft", "stage", "enrich", "compose", "classify", "triage", "route", "compile",
  "plan", "simulate", "validate", "lint",
];
const IDEMPOTENT_HINTS = [
  "set_", "select_", "link_", "unlink_", "align_", "rename_", "update_", "sync_",
  "upsert_", "apply_", "put_", "ensure_",
];
const EXTERNAL_HINTS = [
  "send_", "post_", "publish", "deploy", "provision", "trigger_", "notify_", "delete_",
  "remove_", "kill", "terminate", "charge_", "refund_",
];

export class DagCycleError extends Error {
  constructor(message) {
    super(message);
    this.name = "DagCycleError";
  }
}

export class ContractValidationError extends Error {
  constructor(message) {
    super(message);
    this.name = "ContractValidationError";
  }
}

export function estimateTokens(text) {
  if (!text) return 0;
  return Math.max(1, Math.ceil(String(text).length / 4));
}

function slugify(text) {
  const slug = String(text || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug.slice(0, 64) || "overview";
}

function tokenizeKeywords(text, maxKeywords = 24) {
  const matches = String(text || "").toLowerCase().match(/[a-z0-9][a-z0-9_-]{1,32}/g) || [];
  const counts = new Map();
  for (const w of matches) {
    if (!STOP_WORDS.has(w) && !/^\d+$/.test(w)) {
      counts.set(w, (counts.get(w) || 0) + 1);
    }
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, maxKeywords)
    .map(([w]) => w);
}

function parseFrontmatter(markdown) {
  const text = String(markdown || "");
  if (!text.startsWith("---")) return [{}, text];
  const endIdx = text.indexOf("\n---", 3);
  if (endIdx === -1) return [{}, text];

  const fmBlock = text.slice(3, endIdx).trim();
  const body = text.slice(endIdx + 4).trimStart();
  const meta = {};
  let currentKey = null;
  let buf = [];

  for (const line of fmBlock.split(/\r?\n/)) {
    const match = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (match && !/^[ \t]/.test(line)) {
      if (currentKey !== null) {
        meta[currentKey] = buf.join(" ").trim();
      }
      currentKey = match[1];
      const val = match[2].trim();
      buf = [">-", ">", "|", "|-"].includes(val) ? [] : [val.replace(/^['"]|['"]$/g, "")];
    } else if (currentKey !== null) {
      buf.push(line.trim());
    }
  }
  if (currentKey !== null) {
    meta[currentKey] = buf.join(" ").trim();
  }
  return [meta, body];
}

function truncateToTokenBudget(text, maxTokens = DEFAULT_MAX_SLICE_TOKENS) {
  const maxChars = Math.max(32, maxTokens * 4);
  const clean = String(text || "").trim();
  if (clean.length <= maxChars) return clean;
  const marker = "\n... [truncated]";
  let clipped = clean.slice(0, Math.max(16, maxChars - marker.length));
  const fenceCount = (clipped.match(/```/g) || []).length;
  if (fenceCount % 2 === 1) {
    const closeFence = "\n```";
    clipped = clipped.slice(0, Math.max(8, maxChars - marker.length - closeFence.length)).trimEnd() + closeFence;
  } else {
    const lastNl = clipped.lastIndexOf("\n");
    if (lastNl > Math.floor(maxChars / 2)) {
      clipped = clipped.slice(0, lastNl);
    }
  }
  return `${clipped.trimEnd()}${marker}`;
}

export function sliceSkillMarkdown(markdown, options = {}) {
  const opts = typeof options === "string" ? { skillId: options } : options || {};
  const maxTokens = opts.maxTokens ?? DEFAULT_MAX_SLICE_TOKENS;
  const [fm, body] = parseFrontmatter(markdown);
  const resolvedId = slugify(opts.skillId || fm.name || "skill");
  const description = fm.description || "";
  const rawTokens = estimateTokens(markdown);

  const sections = [];
  let curHeading = "Overview";
  let curLines = [];
  let inFence = false;

  for (const line of body.split(/\r?\n/)) {
    if (line.trim().startsWith("```")) {
      inFence = !inFence;
    }
    if (!inFence && /^#{1,3}\s+\S+/.test(line)) {
      if (curLines.some((l) => l.trim().length > 0)) {
        sections.push([curHeading, curLines]);
      }
      curHeading = line.replace(/^#{1,3}\s+/, "").trim();
      curLines = [];
    } else {
      curLines.push(line);
    }
  }
  if (curLines.some((l) => l.trim().length > 0)) {
    sections.push([curHeading, curLines]);
  }
  if (sections.length === 0) {
    sections.push(["Overview", [description || body.trim()]]);
  }

  const slices = [];
  const seenSlugs = new Set();
  for (const [heading, secLines] of sections) {
    const rawSection = secLines.join("\n").trim();
    if (!rawSection) continue;
    const baseSlug = slugify(heading);
    let slug = baseSlug;
    let idx = 2;
    while (seenSlugs.has(slug)) {
      slug = `${baseSlug}-${idx}`;
      idx += 1;
    }
    seenSlugs.add(slug);

    const bounded = truncateToTokenBudget(rawSection, maxTokens);
    slices.push({
      uri: `skill://${resolvedId}#${slug}`,
      skillId: resolvedId,
      heading,
      tokens: estimateTokens(bounded),
      keywords: tokenizeKeywords(`${resolvedId} ${heading} ${bounded}`, 16),
      content: bounded,
    });
  }

  return {
    skillId: resolvedId,
    description,
    rawTokens,
    sliceCount: slices.length,
    slices,
  };
}

export function classifyToolEffect(toolName, description = "", annotations = null) {
  const lname = String(toolName || "").toLowerCase();
  const ann = { ...(annotations || {}) };
  let effect;

  if (ann.readOnlyHint === true) {
    effect = "PURE_READ";
  } else if (
    READ_ONLY_PREFIXES.some((p) => lname.startsWith(p)) &&
    !["update", "create", "post", "send", "delete", "remove", "mutate"].some((m) => lname.includes(m))
  ) {
    effect = "PURE_READ";
  } else if (EXTERNAL_HINTS.some((h) => lname.includes(h))) {
    effect = "EXTERNAL_ACTUATION";
  } else if (EPHEMERAL_HINTS.some((h) => lname.includes(h)) && !lname.includes("execute")) {
    effect = "EPHEMERAL_STAGE";
  } else if (ann.idempotentHint === true || IDEMPOTENT_HINTS.some((h) => lname.includes(h))) {
    effect = "IDEMPOTENT_WRITE";
  } else {
    effect = "STATEFUL_MUTATION";
  }

  const readOnly = Boolean(ann.readOnlyHint ?? effect === "PURE_READ");
  const destructive = Boolean(
    ann.destructiveHint ??
      (effect === "EXTERNAL_ACTUATION" &&
        ["delete", "remove", "kill", "terminate", "purge"].some((d) => lname.includes(d)))
  );
  const idempotent = Boolean(
    ann.idempotentHint ?? ["PURE_READ", "EPHEMERAL_STAGE", "IDEMPOTENT_WRITE"].includes(effect)
  );
  const openWorld = Boolean(
    ann.openWorldHint ??
      (effect === "EXTERNAL_ACTUATION" ||
        ["http", "remote", "webhook", "cloud", "api"].some((w) =>
          String(description).toLowerCase().includes(w)
        ))
  );

  return {
    effectClass: effect,
    annotations: {
      readOnlyHint: readOnly,
      idempotentHint: idempotent,
      destructiveHint: destructive,
      openWorldHint: openWorld,
    },
  };
}

function schemaTypeToTs(spec) {
  if (!spec || typeof spec !== "object") return "unknown";
  if (Array.isArray(spec.enum) && spec.enum.length > 0 && spec.enum.length <= 6) {
    return spec.enum.map((v) => JSON.stringify(v)).join("|");
  }
  const ptype = spec.type || "unknown";
  if (ptype === "array") {
    const itemType = spec.items && typeof spec.items === "object" ? schemaTypeToTs(spec.items) : "unknown";
    return `${itemType}[]`;
  }
  if (ptype === "integer") return "number";
  if (Array.isArray(ptype)) return ptype.map(String).join("|");
  if (ptype === "object" && spec.properties && typeof spec.properties === "object") {
    const inner = Object.keys(spec.properties).sort().slice(0, 4).join(", ");
    return inner ? `{${inner}}` : "Record<string, unknown>";
  }
  return String(ptype);
}

export function compactToolSignature(tool) {
  const name = String(tool?.name || "tool");
  const description = String(tool?.description || "");
  const schema = tool?.inputSchema || tool?.parameters || {};
  const props = schema && typeof schema.properties === "object" && schema.properties ? schema.properties : {};
  const required = new Set(Array.isArray(schema?.required) ? schema.required : []);
  const eff = classifyToolEffect(name, description, tool?.annotations || null);

  const orderedKeys = Object.keys(props).sort((a, b) => {
    const ra = required.has(a) ? 0 : 1;
    const rb = required.has(b) ? 0 : 1;
    return ra - rb || a.localeCompare(b);
  });

  const parts = [];
  for (const key of orderedKeys.slice(0, 10)) {
    const tsType = schemaTypeToTs(props[key]);
    const opt = required.has(key) ? "" : "?";
    parts.push(`${key}${opt}: ${tsType}`);
  }
  if (orderedKeys.length > 10) {
    parts.push(`...+${orderedKeys.length - 10} more`);
  }
  return `${name}({${parts.join(", ")}}) /* ${eff.effectClass} */`;
}

function scoreRelevance(intentTokens, candidateTokens, text) {
  if (intentTokens.size === 0) return 1.0;
  let overlap = 0;
  for (const tok of intentTokens) {
    if (candidateTokens.has(tok)) overlap += 1;
  }
  const lower = String(text || "").toLowerCase();
  let bonus = 0;
  for (const tok of intentTokens) {
    if (lower.includes(tok)) bonus += 0.25;
  }
  return Number((overlap + bonus).toFixed(4));
}

function stableJson(value) {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(stableJson).join(",")}]`;
  const keys = Object.keys(value).sort();
  return `{${keys.map((k) => `${JSON.stringify(k)}:${stableJson(value[k])}`).join(",")}}`;
}

export function compileCapsule(inputOrIntent, skillsArg, toolsArg, optsArg = {}) {
  const config =
    typeof inputOrIntent === "object" && inputOrIntent !== null
      ? inputOrIntent
      : { intent: inputOrIntent, skills: skillsArg || [], tools: toolsArg || [], ...optsArg };

  const intent = String(config.intent || "");
  const skills = Array.isArray(config.skills) ? config.skills : [];
  const tools = Array.isArray(config.tools) ? config.tools : [];
  const maxSlices = config.maxSlices ?? 6;
  const maxTokensPerSlice = config.maxTokensPerSlice ?? DEFAULT_MAX_SLICE_TOKENS;
  const maxTools = config.maxTools ?? 12;

  const intentTokens = new Set(tokenizeKeywords(intent, 20));
  let rawSkillTokens = 0;
  const scoredSlices = [];

  skills.forEach((item, idx) => {
    const md = typeof item === "string" ? item : String(item?.markdown || item?.content || "");
    const sid = typeof item === "string" ? undefined : item?.id || item?.skillId || `skill-${idx + 1}`;
    const sliced = sliceSkillMarkdown(md, { skillId: sid, maxTokens: maxTokensPerSlice });
    rawSkillTokens += sliced.rawTokens;
    for (const sl of sliced.slices) {
      const score = scoreRelevance(intentTokens, new Set(sl.keywords), `${sl.heading} ${sl.content}`);
      scoredSlices.push([score, sl]);
    }
  });

  scoredSlices.sort((a, b) => b[0] - a[0] || a[1].uri.localeCompare(b[1].uri));
  const selectedSlices = scoredSlices.slice(0, maxSlices).map((x) => x[1]);
  const slicedSkillTokens = selectedSlices.reduce((acc, s) => acc + s.tokens, 0);

  let rawSchemaTokens = 0;
  const scoredTools = [];
  for (const tool of tools) {
    const rawTok = estimateTokens(stableJson(tool));
    rawSchemaTokens += rawTok;
    const name = String(tool?.name || "tool");
    const desc = String(tool?.description || "");
    const eff = classifyToolEffect(name, desc, tool?.annotations || null);
    const sig = compactToolSignature(tool);
    const compactTok = estimateTokens(`${sig} ${desc.slice(0, 160)}`);
    const kw = new Set(tokenizeKeywords(`${name.replace(/_/g, " ")} ${desc}`, 16));
    const score = scoreRelevance(intentTokens, kw, `${name} ${desc}`);
    scoredTools.push([
      score,
      {
        name,
        effectClass: eff.effectClass,
        annotations: eff.annotations,
        compactSignature: sig,
        description: desc.slice(0, 200),
        rawTokens: rawTok,
        compactTokens: compactTok,
      },
    ]);
  }

  scoredTools.sort((a, b) => b[0] - a[0] || a[1].name.localeCompare(b[1].name));
  const selectedTools = scoredTools.slice(0, maxTools).map((x) => x[1]);
  const compactSignatureTokens = selectedTools.reduce((acc, t) => acc + t.compactTokens, 0);

  const tokenSavingsPct =
    rawSchemaTokens > 0
      ? Number((((rawSchemaTokens - compactSignatureTokens) / rawSchemaTokens) * 100).toFixed(2))
      : 0;
  const skillSavingsPct =
    rawSkillTokens > 0
      ? Number((((rawSkillTokens - slicedSkillTokens) / rawSkillTokens) * 100).toFixed(2))
      : 0;

  const seed = stableJson({
    intent,
    slices: selectedSlices.map((s) => s.uri),
    tools: selectedTools.map((t) => t.name),
  });
  const capsuleId = `cap_${createHash("sha256").update(seed).digest("hex").slice(0, 12)}`;

  return {
    capsuleId,
    extension: "systems.inceptionengine/capsules",
    intent,
    slices: selectedSlices,
    tools: selectedTools,
    metrics: {
      rawSchemaTokens,
      compactSignatureTokens,
      tokenSavingsPct,
      rawSkillTokens,
      slicedSkillTokens,
      skillSavingsPct,
    },
  };
}

export function extractDotPath(data, path) {
  if (!path) return data;
  let current = data;
  const segmentRe = /([^[.\]]+)|\[(\d+)\]/g;
  let match;
  while ((match = segmentRe.exec(String(path).trim())) !== null) {
    const [, key, index] = match;
    if (key !== undefined) {
      if (current !== null && typeof current === "object" && !Array.isArray(current)) {
        if (!Object.prototype.hasOwnProperty.call(current, key)) {
          throw new Error(`Path segment '${key}' not found in object`);
        }
        current = current[key];
      } else if (Array.isArray(current) && /^\d+$/.test(key)) {
        const idx = Number(key);
        if (idx < 0 || idx >= current.length) throw new Error(`Array index ${idx} out of range`);
        current = current[idx];
      } else {
        throw new Error(`Cannot traverse key '${key}' on ${typeof current}`);
      }
    } else if (index !== undefined) {
      const idx = Number(index);
      if (!Array.isArray(current) || idx < 0 || idx >= current.length) {
        throw new Error(`Array index [${idx}] out of range`);
      }
      current = current[idx];
    }
  }
  return current;
}

function summarizePayload(value) {
  if (Array.isArray(value)) return { kind: "array", length: value.length };
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value);
    return { kind: "object", keyCount: keys.length, keys: keys.slice(0, 12) };
  }
  if (typeof value === "string") {
    return { kind: "string", length: value.length, preview: value.slice(0, 120) };
  }
  return { kind: typeof value };
}

export class ClaimCheckStore {
  constructor(thresholdBytes = DEFAULT_THRESHOLD_BYTES) {
    if (thresholdBytes < 64) {
      throw new RangeError("thresholdBytes must be >= 64");
    }
    this.thresholdBytes = thresholdBytes;
    this._store = new Map();
    this._sizes = new Map();
  }

  static parseUri(uri) {
    const str = String(uri || "");
    const hashIdx = str.indexOf("#");
    if (hashIdx === -1) return [str, null];
    return [str.slice(0, hashIdx), str.slice(hashIdx + 1) || null];
  }

  put(value) {
    const rawStr = stableJson(value);
    const bytes = Buffer.byteLength(rawStr, "utf8");
    const sha256 = createHash("sha256").update(rawStr, "utf8").digest("hex");
    const uri = `${HANDLE_URI_PREFIX}${sha256}`;
    this._store.set(uri, value);
    this._sizes.set(uri, bytes);
    return {
      _claimCheck: true,
      extension: "systems.inceptionengine/claim-check",
      uri,
      sha256,
      bytes,
      summary: summarizePayload(value),
    };
  }

  spillIfNeeded(value) {
    const bytes = Buffer.byteLength(stableJson(value), "utf8");
    if (bytes <= this.thresholdBytes) return value;
    return this.put(value);
  }

  has(uri) {
    const [baseUri] = ClaimCheckStore.parseUri(uri);
    return this._store.has(baseUri);
  }

  resolve(uri, path = null) {
    const [baseUri, fragPath] = ClaimCheckStore.parseUri(uri);
    if (!this._store.has(baseUri)) {
      throw new Error(`Unknown claim-check handle: ${baseUri}`);
    }
    const target = this._store.get(baseUri);
    const effectivePath = path || fragPath;
    return effectivePath ? extractDotPath(target, effectivePath) : target;
  }

  readSlice(uri, { path = null, offset = 0, limit = 20 } = {}) {
    if (offset < 0) throw new RangeError("offset must be >= 0");
    if (limit < 1) throw new RangeError("limit must be >= 1");
    const resolved = this.resolve(uri, path);
    const [baseUri] = ClaimCheckStore.parseUri(uri);
    if (Array.isArray(resolved)) {
      return {
        uri: baseUri,
        path,
        kind: "array",
        total: resolved.length,
        offset,
        limit,
        items: resolved.slice(offset, offset + limit),
      };
    }
    if (resolved !== null && typeof resolved === "object") {
      const keys = Object.keys(resolved);
      const sliced = {};
      for (const k of keys.slice(offset, offset + limit)) {
        sliced[k] = resolved[k];
      }
      return {
        uri: baseUri,
        path,
        kind: "object",
        total: keys.length,
        offset,
        limit,
        value: sliced,
      };
    }
    if (typeof resolved === "string") {
      return {
        uri: baseUri,
        path,
        kind: "string",
        total: resolved.length,
        offset,
        limit,
        value: resolved.slice(offset, offset + limit),
      };
    }
    return {
      uri: baseUri,
      path,
      kind: typeof resolved,
      value: resolved,
    };
  }

  listHandles() {
    return [...this._store.entries()].map(([uri, val]) => ({
      uri,
      bytes: this._sizes.get(uri),
      summary: summarizePayload(val),
    }));
  }
}

const NODE_REF_SCAN_RE = /\$node\.([A-Za-z0-9_-]+)/g;
const NODE_REF_EXACT_RE = /^\$node\.([A-Za-z0-9_-]+)(?:\.(.+))?$/;
const HANDLE_REF_EXACT_RE = /^\$handle:(mcp3:\/\/handle\/[0-9a-fA-F]+)(?:#(.+))?$/;
const INPUT_REF_EXACT_RE = /^\$input\.(.+)$/;
const RESULT_REF_EXACT_RE = /^\$result(?:\.(.+))?$/;
const INTERP_TOKEN_RE = /(\$(?:node\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_.\[\]-]+)?|handle:mcp3:\/\/handle\/[0-9a-fA-F]+(?:#[A-Za-z0-9_.\[\]-]+)?|input\.[A-Za-z0-9_.\[\]-]+|result(?:\.[A-Za-z0-9_.\[\]-]+)?))/g;

function collectNodeDependencies(value, found) {
  if (typeof value === "string") {
    for (const match of value.matchAll(NODE_REF_SCAN_RE)) {
      found.add(match[1]);
    }
  } else if (Array.isArray(value)) {
    for (const item of value) collectNodeDependencies(item, found);
  } else if (value !== null && typeof value === "object") {
    for (const item of Object.values(value)) collectNodeDependencies(item, found);
  }
}

export function buildTopologicalWaves(nodes) {
  if (!Array.isArray(nodes) || nodes.length === 0) return [];
  const byId = new Map();
  for (const node of nodes) {
    const id = String(node?.id || "").trim();
    if (!id) throw new DagCycleError("Every DAG node must declare a non-empty 'id'");
    if (byId.has(id)) throw new DagCycleError(`Duplicate DAG node id: '${id}'`);
    byId.set(id, { ...node, id });
  }

  const dependents = new Map([...byId.keys()].map((id) => [id, new Set()]));
  const inDegree = new Map();

  for (const [id, node] of byId.entries()) {
    const deps = new Set(Array.isArray(node.dependsOn) ? node.dependsOn : []);
    collectNodeDependencies(node.arguments || {}, deps);
    for (const dep of deps) {
      if (dep === id) throw new DagCycleError(`Node '${id}' cannot depend on itself`);
      if (!byId.has(dep)) throw new DagCycleError(`Node '${id}' references unknown dependency '${dep}'`);
      dependents.get(dep).add(id);
    }
    inDegree.set(id, deps.size);
  }

  let ready = [...inDegree.entries()].filter(([, d]) => d === 0).map(([id]) => id).sort();
  const waves = [];
  let visited = 0;

  while (ready.length > 0) {
    waves.push(ready.map((id) => byId.get(id)));
    visited += ready.length;
    const nextReady = [];
    for (const id of ready) {
      for (const child of dependents.get(id)) {
        const nextDeg = inDegree.get(child) - 1;
        inDegree.set(child, nextDeg);
        if (nextDeg === 0) nextReady.push(child);
      }
    }
    ready = nextReady.sort();
  }

  if (visited !== byId.size) {
    const unresolved = [...inDegree.entries()].filter(([, d]) => d > 0).map(([id]) => id).sort();
    throw new DagCycleError(`Cycle detected involving DAG nodes: ${unresolved.join(", ")}`);
  }

  return waves;
}

function resolveSingleToken(token, nodeOutputs, inputs, claimCheck, currentResult) {
  let m = token.match(NODE_REF_EXACT_RE);
  if (m) {
    const [, stepId, subPath] = m;
    if (!Object.prototype.hasOwnProperty.call(nodeOutputs, stepId)) {
      throw new Error(`Referenced node output '${stepId}' is unavailable`);
    }
    let base = nodeOutputs[stepId];
    if (base && typeof base === "object" && base._claimCheck === true && claimCheck) {
      base = claimCheck.resolve(base.uri);
    }
    return subPath ? extractDotPath(base, subPath) : base;
  }

  m = token.match(HANDLE_REF_EXACT_RE);
  if (m) {
    if (!claimCheck) throw new Error("ClaimCheckStore is required to resolve $handle references");
    return claimCheck.resolve(m[1], m[2] || null);
  }

  m = token.match(INPUT_REF_EXACT_RE);
  if (m) {
    return extractDotPath(inputs, m[1]);
  }

  m = token.match(RESULT_REF_EXACT_RE);
  if (m) {
    return m[1] ? extractDotPath(currentResult, m[1]) : currentResult;
  }

  return token;
}

export function resolveBindings(value, nodeOutputs, inputs = {}, claimCheck = null, currentResult = undefined) {
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (
      NODE_REF_EXACT_RE.test(trimmed) ||
      HANDLE_REF_EXACT_RE.test(trimmed) ||
      INPUT_REF_EXACT_RE.test(trimmed) ||
      RESULT_REF_EXACT_RE.test(trimmed)
    ) {
      return resolveSingleToken(trimmed, nodeOutputs, inputs, claimCheck, currentResult);
    }
    if (value.includes("$")) {
      return value.replace(INTERP_TOKEN_RE, (tok) => {
        const resolved = resolveSingleToken(tok, nodeOutputs, inputs, claimCheck, currentResult);
        return typeof resolved === "object" && resolved !== null ? JSON.stringify(resolved) : String(resolved);
      });
    }
    return value;
  }
  if (Array.isArray(value)) {
    return value.map((item) => resolveBindings(item, nodeOutputs, inputs, claimCheck, currentResult));
  }
  if (value !== null && typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value)) {
      out[k] = resolveBindings(v, nodeOutputs, inputs, claimCheck, currentResult);
    }
    return out;
  }
  return value;
}

function validateExpectedFields(nodeId, result, expectedFields) {
  if (!expectedFields || expectedFields.length === 0) return;
  if (result === null || typeof result !== "object" || Array.isArray(result)) {
    throw new ContractValidationError(
      `Node '${nodeId}' expected object result with fields [${expectedFields.join(", ")}]`
    );
  }
  for (const fieldPath of expectedFields) {
    let val;
    try {
      val = extractDotPath(result, fieldPath);
    } catch {
      throw new ContractValidationError(`Node '${nodeId}' missing expected field '${fieldPath}'`);
    }
    if (val === undefined || val === null) {
      throw new ContractValidationError(`Node '${nodeId}' field '${fieldPath}' resolved to null/undefined`);
    }
  }
}

export async function executeWaveDag({
  nodes,
  runner,
  inputs = {},
  claimCheck = new ClaimCheckStore(),
  memoCache = new Map(),
} = {}) {
  if (typeof runner !== "function") {
    throw new TypeError("runner must be a function (toolName, args) => Promise<any> | any");
  }
  const waves = buildTopologicalWaves(nodes);
  const rawOutputs = {};
  const exposedOutputs = {};
  const traces = [];
  const completedCompensations = [];

  for (let waveIdx = 0; waveIdx < waves.length; waveIdx += 1) {
    const waveNodes = waves[waveIdx];
    const settled = await Promise.all(
      waveNodes.map(async (node) => {
        try {
          const resolvedArgs = resolveBindings(node.arguments || {}, rawOutputs, inputs, claimCheck);
          const isReadOnly = Boolean(node.readOnly);
          const mkey = isReadOnly
            ? createHash("sha256")
                .update(stableJson({ tool: node.toolName, args: resolvedArgs }))
                .digest("hex")
            : null;

          let memoHit = false;
          let rawResult;
          if (mkey && memoCache.has(mkey)) {
            rawResult = memoCache.get(mkey);
            memoHit = true;
          } else {
            rawResult = await runner(node.toolName, resolvedArgs);
            if (mkey) memoCache.set(mkey, rawResult);
          }

          const expected = node.expectedFields || node.expected_fields || [];
          validateExpectedFields(node.id, rawResult, expected);
          const spilled = claimCheck.spillIfNeeded(rawResult);
          return { ok: true, node, rawResult, spilled, memoHit };
        } catch (err) {
          return { ok: false, node, error: err };
        }
      })
    );

    const failures = settled.filter((s) => !s.ok);
    for (const item of settled.filter((s) => s.ok)) {
      const { node, rawResult, spilled, memoHit } = item;
      rawOutputs[node.id] = rawResult;
      exposedOutputs[node.id] = spilled;
      traces.push({
        nodeId: node.id,
        toolName: node.toolName,
        wave: waveIdx,
        memoHit,
        spilled: Boolean(spilled && typeof spilled === "object" && spilled._claimCheck === true),
      });
      if (node.compensate && typeof node.compensate === "object") {
        completedCompensations.push({ nodeId: node.id, compensate: node.compensate, rawResult });
      }
    }

    if (failures.length > 0) {
      const firstErr = failures[0];
      const rollbackLog = [];
      for (const comp of [...completedCompensations].reverse()) {
        const compTool = String(comp.compensate.toolName || "");
        const compArgs = resolveBindings(
          comp.compensate.arguments || {},
          rawOutputs,
          inputs,
          claimCheck,
          comp.rawResult
        );
        try {
          const compRes = await runner(compTool, compArgs);
          rollbackLog.push({
            nodeId: comp.nodeId,
            toolName: compTool,
            status: "compensated",
            result: compRes,
          });
        } catch (compErr) {
          rollbackLog.push({
            nodeId: comp.nodeId,
            toolName: compTool,
            status: "compensation_failed",
            error: compErr?.message || String(compErr),
          });
        }
      }

      return {
        status: "rolled_back",
        extension: "systems.inceptionengine/wave-dag",
        waves: waves.map((w) => w.map((n) => n.id)),
        results: exposedOutputs,
        traces,
        failedNode: firstErr.node.id,
        error: firstErr.error?.message || String(firstErr.error),
        rollback: rollbackLog,
      };
    }
  }

  return {
    status: "completed",
    extension: "systems.inceptionengine/wave-dag",
    waves: waves.map((w) => w.map((n) => n.id)),
    results: exposedOutputs,
    traces,
    rollback: [],
  };
}

const MEGA_WORKFLOW_RE = /\b(orchestrate|execute_all|run_pipeline|multi_step|batch_everything|god_tool|do_everything)\b/i;
const SECRET_FIELD_RE = /(password|passwd|secret|api[_-]?key|private[_-]?key|bearer[_-]?token|access[_-]?token|client[_-]?secret|auth[_-]?token)/i;
const SECRET_LITERAL_RE = /(-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer\s+[A-Za-z0-9._-]{20,})/i;
const OUTPUT_CONTRACT_RE = /\b(returns?|outputs?|produces?|yields?|emits?|response\s+contains)\b/i;

function gradeForScore(score) {
  if (score >= 95) return "A+";
  if (score >= 85) return "A";
  if (score >= 75) return "B";
  if (score >= 60) return "C";
  return "F";
}

export function auditToolSchema(tool) {
  const name = String(tool?.name || "");
  const description = String(tool?.description || "");
  const schema = tool?.inputSchema || tool?.parameters || {};
  const props = schema && typeof schema.properties === "object" && schema.properties ? schema.properties : {};
  const annotations = tool?.annotations && typeof tool.annotations === "object" ? tool.annotations : {};
  const findings = [];

  let purityScore = 25;
  if (!name) {
    purityScore -= 10;
    findings.push({ category: "atomicPrimitivePurity", message: "Tool is missing a name." });
  }
  if (MEGA_WORKFLOW_RE.test(`${name} ${description}`)) {
    purityScore -= 15;
    findings.push({
      category: "atomicPrimitivePurity",
      message: "Tool name or description suggests a multi-step mega-workflow instead of an atomic primitive.",
    });
  }
  for (const pkey of ["action", "operation", "command", "mode"]) {
    const pspec = props[pkey];
    if (pspec && Array.isArray(pspec.enum) && pspec.enum.length > 8) {
      purityScore -= 10;
      findings.push({
        category: "atomicPrimitivePurity",
        message: `Dispatcher parameter '${pkey}' has ${pspec.enum.length} enum branches (> 8); split into dedicated tools.`,
      });
      break;
    }
  }
  purityScore = Math.max(0, purityScore);

  const rawTokens = estimateTokens(stableJson(tool || {}));
  let budgetScore = 20;
  if (rawTokens <= 450) {
    budgetScore = 20;
  } else if (rawTokens <= 700) {
    budgetScore = 14;
    findings.push({
      category: "tokenBudget",
      message: `Tool schema uses ~${rawTokens} tokens (> 450 target); trim verbose property prose.`,
    });
  } else if (rawTokens <= 1000) {
    budgetScore = 8;
    findings.push({
      category: "tokenBudget",
      message: `Tool schema uses ~${rawTokens} tokens (> 700); consider splitting nested sub-objects.`,
    });
  } else {
    budgetScore = 2;
    findings.push({
      category: "tokenBudget",
      message: `Tool schema bloat (~${rawTokens} tokens > 1000); compile via Capability Capsule.`,
    });
  }

  const requiredHints = ["readOnlyHint", "idempotentHint", "destructiveHint", "openWorldHint"];
  let annScore = 0;
  const missingHints = [];
  for (const hint of requiredHints) {
    if (typeof annotations[hint] === "boolean") {
      annScore += 5;
    } else {
      missingHints.push(hint);
    }
  }
  if (missingHints.length > 0) {
    findings.push({
      category: "mcpAnnotations",
      message: `Missing explicit boolean MCP annotations: ${missingHints.join(", ")}.`,
    });
  }

  const hasOutputSchema = Boolean(tool?.outputSchema && typeof tool.outputSchema === "object" && Object.keys(tool.outputSchema).length > 0);
  const hasOutputProse = OUTPUT_CONTRACT_RE.test(description) && description.trim().length >= 20;
  let contractScore = 0;
  if (hasOutputSchema && hasOutputProse) {
    contractScore = 15;
  } else if (hasOutputSchema || hasOutputProse) {
    contractScore = hasOutputProse ? 12 : 13;
  } else if (description.trim().length >= 16) {
    contractScore = 7;
    findings.push({
      category: "outputContractClarity",
      message: "Document what fields or structure the tool returns, or attach an explicit outputSchema.",
    });
  } else {
    findings.push({
      category: "outputContractClarity",
      message: "Tool lacks both a clear description and an outputSchema contract.",
    });
  }

  let hygieneScore = 20;
  for (const [pkey, pspec] of Object.entries(props)) {
    if (SECRET_FIELD_RE.test(pkey)) {
      hygieneScore -= 10;
      findings.push({
        category: "secretFreeHygiene",
        message: `Parameter '${pkey}' accepts raw credentials through model tool arguments; inject auth via host context instead.`,
      });
    }
    if (pspec && typeof pspec === "object" && SECRET_LITERAL_RE.test(JSON.stringify(pspec))) {
      hygieneScore -= 15;
      findings.push({
        category: "secretFreeHygiene",
        message: `Parameter '${pkey}' contains an embedded token or private key literal.`,
      });
    }
  }
  if (SECRET_LITERAL_RE.test(description)) {
    hygieneScore -= 15;
    findings.push({
      category: "secretFreeHygiene",
      message: "Tool description contains an embedded credential or private key literal.",
    });
  }
  hygieneScore = Math.max(0, hygieneScore);

  const score = purityScore + budgetScore + annScore + contractScore + hygieneScore;
  return {
    toolName: name,
    score,
    maxScore: 100,
    grade: gradeForScore(score),
    passed: score >= 80,
    rawTokens,
    compactSignature: compactToolSignature(tool || {}),
    breakdown: {
      atomicPrimitivePurity: purityScore,
      tokenBudget: budgetScore,
      mcpAnnotations: annScore,
      outputContractClarity: contractScore,
      secretFreeHygiene: hygieneScore,
    },
    findings,
  };
}
