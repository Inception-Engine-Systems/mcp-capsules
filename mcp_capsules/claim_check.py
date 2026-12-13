"""4 KB Claim-Check Handle Vault for oversized MCP tool payloads."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_THRESHOLD_BYTES = 4096
HANDLE_URI_PREFIX = "mcp3://handle/"

_SEGMENT_RE = re.compile(r"([^[.\]]+)|\[(\d+)\]")


def extract_dot_path(data: Any, path: Optional[str]) -> Any:
    """Resolve dot/bracket paths (e.g. 'records[0].id' or 'items.0.name') safely."""
    if not path:
        return data
    current = data
    for match in _SEGMENT_RE.finditer(path.strip()):
        key, index = match.group(1), match.group(2)
        if key is not None:
            if isinstance(current, dict):
                if key not in current:
                    raise KeyError(f"Path segment '{key}' not found in object")
                current = current[key]
            elif isinstance(current, list) and key.isdigit():
                idx = int(key)
                if idx < 0 or idx >= len(current):
                    raise IndexError(f"List index {idx} out of range")
                current = current[idx]
            else:
                raise KeyError(f"Cannot traverse key '{key}' on {type(current).__name__}")
        elif index is not None:
            idx = int(index)
            if not isinstance(current, list) or idx < 0 or idx >= len(current):
                raise IndexError(f"List index [{idx}] out of range")
            current = current[idx]
    return current


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _summarize_payload(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        keys = list(value.keys())
        return {"kind": "object", "keyCount": len(keys), "keys": keys[:12]}
    if isinstance(value, list):
        return {"kind": "array", "length": len(value)}
    if isinstance(value, str):
        return {"kind": "string", "length": len(value), "preview": value[:120]}
    return {"kind": type(value).__name__}


class ClaimCheckVault:
    """In-memory content-addressed store spilling payloads > threshold_bytes to mcp3://handle/<sha256>."""

    def __init__(self, threshold_bytes: int = DEFAULT_THRESHOLD_BYTES) -> None:
        if threshold_bytes < 64:
            raise ValueError("threshold_bytes must be >= 64")
        self.threshold_bytes = threshold_bytes
        self._store: Dict[str, Any] = {}
        self._sizes: Dict[str, int] = {}

    def put(self, value: Any) -> Dict[str, Any]:
        """Store a value unconditionally and return its compact Claim-Check handle envelope."""
        raw_bytes = _canonical_json_bytes(value)
        digest = hashlib.sha256(raw_bytes).hexdigest()
        uri = f"{HANDLE_URI_PREFIX}{digest}"
        self._store[uri] = value
        self._sizes[uri] = len(raw_bytes)
        return {
            "_claimCheck": True,
            "extension": "systems.inceptionengine/claim-check",
            "uri": uri,
            "sha256": digest,
            "bytes": len(raw_bytes),
            "summary": _summarize_payload(value),
        }

    def spill_if_needed(self, value: Any) -> Any:
        """Spill value to a Claim-Check handle if its serialized UTF-8 byte length exceeds threshold_bytes."""
        raw_bytes = _canonical_json_bytes(value)
        if len(raw_bytes) <= self.threshold_bytes:
            return value
        return self.put(value)

    def has(self, uri: str) -> bool:
        base_uri, _ = self.parse_uri(uri)
        return base_uri in self._store

    @staticmethod
    def parse_uri(uri: str) -> Tuple[str, Optional[str]]:
        if "#" in uri:
            base, frag = uri.split("#", 1)
            return base, frag or None
        return uri, None

    def resolve(self, uri: str, path: Optional[str] = None) -> Any:
        """Retrieve a stored payload (and optional dot-path projection) by handle URI."""
        base_uri, frag_path = self.parse_uri(uri)
        if base_uri not in self._store:
            raise KeyError(f"Unknown claim-check handle: {base_uri}")
        target = self._store[base_uri]
        effective_path = path or frag_path
        if effective_path:
            return extract_dot_path(target, effective_path)
        return target

    def read_slice(
        self,
        uri: str,
        path: Optional[str] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Read a bounded slice or projection from a Claim-Check handle."""
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if limit < 1:
            raise ValueError("limit must be >= 1")
        resolved = self.resolve(uri, path=path)
        base_uri, _ = self.parse_uri(uri)
        if isinstance(resolved, list):
            total = len(resolved)
            items = resolved[offset : offset + limit]
            return {
                "uri": base_uri,
                "path": path,
                "kind": "array",
                "total": total,
                "offset": offset,
                "limit": limit,
                "items": items,
            }
        if isinstance(resolved, dict):
            keys = list(resolved.keys())
            sliced_keys = keys[offset : offset + limit]
            return {
                "uri": base_uri,
                "path": path,
                "kind": "object",
                "total": len(keys),
                "offset": offset,
                "limit": limit,
                "value": {k: resolved[k] for k in sliced_keys},
            }
        if isinstance(resolved, str):
            return {
                "uri": base_uri,
                "path": path,
                "kind": "string",
                "total": len(resolved),
                "offset": offset,
                "limit": limit,
                "value": resolved[offset : offset + limit],
            }
        return {
            "uri": base_uri,
            "path": path,
            "kind": type(resolved).__name__,
            "value": resolved,
        }

    def list_handles(self) -> List[Dict[str, Any]]:
        return [
            {"uri": uri, "bytes": self._sizes[uri], "summary": _summarize_payload(val)}
            for uri, val in self._store.items()
        ]
