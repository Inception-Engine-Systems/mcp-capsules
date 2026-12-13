# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 1.0.x   | :white_check_mark: |

## Reporting a Vulnerability

Inception Engine Systems takes the security of `mcp-capsules` and the Model Context Protocol ecosystem seriously.

If you discover a security issue (such as handle traversal, unintended expression evaluation in `$node` / `$handle` bindings, or credential exposure in schema linting):

1. **Do not** open a public GitHub issue with exploit details.
2. Submit a private report via GitHub Security Advisories at `https://github.com/Inception-Engine-Systems/mcp-capsules/security/advisories/new` or contact the maintainer through `https://inceptionengine.systems`.
3. Include a minimal reproduction, affected version, and expected vs. actual behavior.

We acknowledge vulnerability reports within 48 hours and publish coordinated advisories with fixes as soon as verification completes.

## Security Design Guarantees

- **Zero Dynamic Code Execution**: Binding expressions (`$node.<id>.<path>`, `$handle:<uri>#<path>`, `$input.<key>`) are resolved strictly via static path parsing and property lookup, never `eval` or `Function`.
- **Content-Addressed Claim-Check Handles**: Oversized payloads (`> 4,096` bytes) are keyed by SHA-256 digest (`mcp3://handle/<sha256>`) with bounded projection and array slicing.
- **Zero Runtime Dependencies**: Both the Python and Node.js packages use only standard library modules, eliminating third-party supply-chain exposure.
