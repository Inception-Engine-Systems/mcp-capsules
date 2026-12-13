"""Conformance vectors for SEP-3635 4 KB Claim-Check Handle Projection & Slicing."""

from __future__ import annotations

from typing import Any

from mcp_capsules import ClaimCheckVault, DEFAULT_THRESHOLD_BYTES, HANDLE_URI_PREFIX

SEP3635_CLAIM_CHECK_VECTORS: list[dict[str, Any]] = [
    {
        "id": "sep3635-small-payload-inline",
        "description": "Payloads <= 4096 UTF-8 bytes stay inline without spilling to a handle.",
        "thresholdBytes": DEFAULT_THRESHOLD_BYTES,
        "payload": {"status": "ok", "items": [{"id": 1, "name": "alpha"}]},
        "expectSpill": False,
    },
    {
        "id": "sep3635-oversized-array-spill-and-slice",
        "description": "Payloads > 4096 UTF-8 bytes spill to mcp3://handle/<sha256> and support bounded path slices.",
        "thresholdBytes": DEFAULT_THRESHOLD_BYTES,
        "payload": {
            "records": [
                {"id": f"rec-{idx:04d}", "blob": "x" * 160, "index": idx}
                for idx in range(40)
            ]
        },
        "expectSpill": True,
        "slicePath": "records",
        "offset": 5,
        "limit": 3,
        "expectedIds": ["rec-0005", "rec-0006", "rec-0007"],
    },
]


def verify_sep3635_vectors() -> dict[str, Any]:
    """Execute all SEP-3635 Claim-Check conformance vectors and return structured results."""
    results: list[dict[str, Any]] = []
    for vec in SEP3635_CLAIM_CHECK_VECTORS:
        vault = ClaimCheckVault(threshold_bytes=int(vec["thresholdBytes"]))
        spilled = vault.spill_if_needed(vec["payload"])
        did_spill = isinstance(spilled, dict) and bool(spilled.get("_claimCheck"))
        passed = did_spill == bool(vec["expectSpill"])
        detail: dict[str, Any] = {"id": vec["id"], "didSpill": did_spill}

        if vec["expectSpill"]:
            uri = str(spilled["uri"])
            passed = passed and uri.startswith(HANDLE_URI_PREFIX) and int(spilled["bytes"]) > int(vec["thresholdBytes"])
            sliced = vault.read_slice(
                uri,
                path=vec["slicePath"],
                offset=int(vec["offset"]),
                limit=int(vec["limit"]),
            )
            got_ids = [item["id"] for item in sliced["items"]]
            passed = passed and (got_ids == vec["expectedIds"])
            detail["uri"] = uri
            detail["gotIds"] = got_ids

        detail["passed"] = passed
        results.append(detail)

    return {
        "spec": "SEP-3635",
        "passed": all(r["passed"] for r in results),
        "total": len(results),
        "results": results,
    }
