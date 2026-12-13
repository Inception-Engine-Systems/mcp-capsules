# Changelog

All notable changes to `mcp-capsules` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-13

### Added
- Conformance vector suites for SEP-3635 Claim-Check Handle projection/slicing (`conformance/sep3635_claim_check_vectors.py`) and SEP-2640 AST Skills Capsule slicing & effect classification (`conformance/sep2640_skills_capsule_vectors.py`), covered by `tests/test_conformance_vectors.py`.

## [1.0.1] - 2026-12-13

### Added
- Canonical architecture essay (`docs/article.html`) with bespoke vector/PNG architecture diagrams (`docs/hero-architecture.svg`, `docs/hero-architecture.png`).
- Cross-links across `README.md`, `llms.txt`, `docs/index.html`, and `docs/article.html` connecting the interactive workbench, web canonical edition, and live Medium publication.
- Normalized canonical Apache-2.0 `LICENSE` text for deterministic SPDX detection.

## [1.0.0] - 2026-12-13

### Added
- **Specification Enhancement Proposal (`specs/SEP-CAPSULES-DAGS-CLAIMCHECK.md`)**: Formal MCP Extensions Track proposal defining `systems.inceptionengine/capsules`, `systems.inceptionengine/wave-dag`, and `systems.inceptionengine/claim-check`.
- **Zero-Dependency Python 3.10+ SDK & CLI (`mcp_capsules`)**:
  - `slice_skill_markdown` and `compile_capsule` for AST-bounded Markdown micro-slicing (`<= 350` tokens per slice) and compact TypeScript signature compilation (~80%+ schema token savings).
  - `build_topological_waves` and `execute_wave_dag` for deterministic Kahn parallel-wave execution, `$node.<id>.<path>` / `$handle:<uri>#<path>` / `$input.<key>` zero-copy RAM wiring, SHA-256 pure-read memoization, `expected_fields` output contract verification, and automatic reverse-topological Saga compensating rollback.
  - `ClaimCheckVault` with `4,096`-byte spill threshold to `mcp3://handle/<sha256>` handles plus dot-path projection and array slice pagination.
  - `audit_tool_schema` 100-point MCP Host-Orchestration Purity Linter scoring atomic primitive purity, token budget, MCP `annotations`, output contract clarity, and secret-free schema hygiene.
  - CLI entrypoint `mcp-capsules` (`compile`, `run-dag`, `lint`, `read-handle`).
- **Zero-Dependency TypeScript / Node 20+ ESM SDK (`@inception-engine-systems/mcp-capsules`)**:
  - Full ESM implementation (`src/index.mjs`) and strict TypeScript declarations (`src/index.d.ts`) mirroring all capsule, DAG/Saga, claim-check, and schema-purity capabilities.
- **Interactive Zero-Login Workbench (`docs/index.html`)**:
  - Self-contained client-side studio for live skill/schema capsule compression, parallel-wave & Saga rollback simulation, 4 KB claim-check handle slicing, and 100-point tool schema linting.
- **CI Workflow (`.github/workflows/ci.yml`)**: Automated Python `unittest`, Node `--test`, and static hygiene verification.
