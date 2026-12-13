export const DEFAULT_MAX_SLICE_TOKENS: number;
export const DEFAULT_THRESHOLD_BYTES: number;
export const HANDLE_URI_PREFIX: string;

export type EffectClass =
  | "PURE_READ"
  | "EPHEMERAL_STAGE"
  | "IDEMPOTENT_WRITE"
  | "STATEFUL_MUTATION"
  | "EXTERNAL_ACTUATION";

export const EFFECT_CLASSES: readonly EffectClass[];

export interface McpAnnotations {
  readOnlyHint: boolean;
  idempotentHint: boolean;
  destructiveHint: boolean;
  openWorldHint: boolean;
}

export interface ToolDefinition {
  name: string;
  description?: string;
  annotations?: Partial<McpAnnotations>;
  inputSchema?: Record<string, unknown>;
  parameters?: Record<string, unknown>;
  outputSchema?: Record<string, unknown>;
}

export interface SkillSlice {
  uri: string;
  skillId: string;
  heading: string;
  tokens: number;
  keywords: string[];
  content: string;
}

export interface SlicedSkillResult {
  skillId: string;
  description: string;
  rawTokens: number;
  sliceCount: number;
  slices: SkillSlice[];
}

export interface CompiledTool {
  name: string;
  effectClass: EffectClass;
  annotations: McpAnnotations;
  compactSignature: string;
  description: string;
  rawTokens: number;
  compactTokens: number;
}

export interface CapsuleResult {
  capsuleId: string;
  extension: "systems.inceptionengine/capsules";
  intent: string;
  slices: SkillSlice[];
  tools: CompiledTool[];
  metrics: {
    rawSchemaTokens: number;
    compactSignatureTokens: number;
    tokenSavingsPct: number;
    rawSkillTokens: number;
    slicedSkillTokens: number;
    skillSavingsPct: number;
  };
}

export interface ClaimCheckEnvelope<T = unknown> {
  _claimCheck: true;
  extension: "systems.inceptionengine/claim-check";
  uri: string;
  sha256: string;
  bytes: number;
  summary: Record<string, unknown>;
}

export interface ClaimCheckSliceResult<T = unknown> {
  uri: string;
  path: string | null;
  kind: string;
  total?: number;
  offset?: number;
  limit?: number;
  items?: T[];
  value?: unknown;
}

export interface DagCompensation {
  toolName: string;
  arguments?: Record<string, unknown>;
}

export interface DagNode {
  id: string;
  toolName: string;
  arguments?: Record<string, unknown>;
  dependsOn?: string[];
  readOnly?: boolean;
  expectedFields?: string[];
  expected_fields?: string[];
  compensate?: DagCompensation;
}

export interface DagExecutionResult {
  status: "completed" | "rolled_back";
  extension: "systems.inceptionengine/wave-dag";
  waves: string[][];
  results: Record<string, unknown>;
  traces: Array<{
    nodeId: string;
    toolName: string;
    wave: number;
    memoHit: boolean;
    spilled: boolean;
  }>;
  failedNode?: string;
  error?: string;
  rollback: Array<{
    nodeId: string;
    toolName: string;
    status: "compensated" | "compensation_failed";
    result?: unknown;
    error?: string;
  }>;
}

export interface ToolAuditReport {
  toolName: string;
  score: number;
  maxScore: 100;
  grade: "A+" | "A" | "B" | "C" | "F";
  passed: boolean;
  rawTokens: number;
  compactSignature: string;
  breakdown: {
    atomicPrimitivePurity: number;
    tokenBudget: number;
    mcpAnnotations: number;
    outputContractClarity: number;
    secretFreeHygiene: number;
  };
  findings: Array<{ category: string; message: string }>;
}

export class DagCycleError extends Error {}
export class ContractValidationError extends Error {}

export function estimateTokens(text: string): number;
export function sliceSkillMarkdown(
  markdown: string,
  options?: string | { skillId?: string; maxTokens?: number }
): SlicedSkillResult;
export function classifyToolEffect(
  toolName: string,
  description?: string,
  annotations?: Partial<McpAnnotations> | null
): { effectClass: EffectClass; annotations: McpAnnotations };
export function compactToolSignature(tool: ToolDefinition): string;
export function compileCapsule(
  config: {
    intent: string;
    skills?: Array<string | { id?: string; skillId?: string; markdown?: string; content?: string }>;
    tools?: ToolDefinition[];
    maxSlices?: number;
    maxTokensPerSlice?: number;
    maxTools?: number;
  }
): CapsuleResult;
export function compileCapsule(
  intent: string,
  skills: Array<string | { id?: string; skillId?: string; markdown?: string; content?: string }>,
  tools: ToolDefinition[],
  options?: { maxSlices?: number; maxTokensPerSlice?: number; maxTools?: number }
): CapsuleResult;

export function extractDotPath(data: unknown, path?: string | null): unknown;

export class ClaimCheckStore {
  readonly thresholdBytes: number;
  constructor(thresholdBytes?: number);
  static parseUri(uri: string): [string, string | null];
  put(value: unknown): ClaimCheckEnvelope;
  spillIfNeeded<T>(value: T): T | ClaimCheckEnvelope<T>;
  has(uri: string): boolean;
  resolve(uri: string, path?: string | null): unknown;
  readSlice(
    uri: string,
    options?: { path?: string | null; offset?: number; limit?: number }
  ): ClaimCheckSliceResult;
  listHandles(): Array<{ uri: string; bytes: number; summary: Record<string, unknown> }>;
}

export function buildTopologicalWaves(nodes: DagNode[]): DagNode[][];
export function resolveBindings(
  value: unknown,
  nodeOutputs: Record<string, unknown>,
  inputs?: Record<string, unknown>,
  claimCheck?: ClaimCheckStore | null,
  currentResult?: unknown
): unknown;
export function executeWaveDag(options: {
  nodes: DagNode[];
  runner: (toolName: string, args: Record<string, unknown>) => unknown | Promise<unknown>;
  inputs?: Record<string, unknown>;
  claimCheck?: ClaimCheckStore;
  memoCache?: Map<string, unknown>;
}): Promise<DagExecutionResult>;

export function auditToolSchema(tool: ToolDefinition): ToolAuditReport;
