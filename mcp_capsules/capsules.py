"""AST Markdown skill micro-slicer and compact TypeScript tool signature compiler."""

from __future__ import annotations

import collections
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

DEFAULT_MAX_SLICE_TOKENS = 350

EFFECT_CLASSES = (
    "PURE_READ",
    "EPHEMERAL_STAGE",
    "IDEMPOTENT_WRITE",
    "STATEFUL_MUTATION",
    "EXTERNAL_ACTUATION",
)

_STOP_WORDS: Set[str] = {
    "a", "an", "the", "and", "or", "but", "is", "are", "was", "were", "to", "for",
    "of", "with", "in", "on", "at", "by", "from", "as", "into", "how", "what", "when",
    "use", "using", "used", "via", "this", "that", "it", "be", "can", "will", "all",
    "any", "only", "not", "if", "per", "your", "our", "make", "run", "get",
}

_READ_ONLY_PREFIXES = (
    "get_", "list_", "search_", "read_", "query_", "inspect_", "check_", "audit_",
    "preview_", "measure_", "discover_", "status", "fetch_", "view_",
)
_EPHEMERAL_HINTS = (
    "draft", "stage", "enrich", "compose", "classify", "triage", "route", "compile",
    "plan", "simulate", "validate", "lint",
)
_IDEMPOTENT_HINTS = (
    "set_", "select_", "link_", "unlink_", "align_", "rename_", "update_", "sync_",
    "upsert_", "apply_", "put_", "ensure_",
)
_EXTERNAL_HINTS = (
    "send_", "post_", "publish", "deploy", "provision", "trigger_", "notify_", "delete_",
    "remove_", "kill", "terminate", "charge_", "refund_",
)


def estimate_tokens(text: str) -> int:
    """Estimate token count using deterministic 4-chars-per-token ceiling."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:64] or "overview"


def _tokenize_keywords(text: str, max_keywords: int = 24) -> List[str]:
    words = re.findall(r"[a-z0-9][a-z0-9_-]{1,32}", text.lower())
    counts: collections.Counter[str] = collections.Counter()
    for word in words:
        if word not in _STOP_WORDS and not word.isdigit():
            counts[word] += 1
    return [w for w, _ in counts.most_common(max_keywords)]


def _parse_frontmatter(md_text: str) -> Tuple[Dict[str, str], str]:
    if not md_text.startswith("---"):
        return {}, md_text
    end_idx = md_text.find("\n---", 3)
    if end_idx == -1:
        return {}, md_text
    fm_block = md_text[3:end_idx].strip()
    body = md_text[end_idx + 4 :].lstrip()
    meta: Dict[str, str] = {}
    current_key: Optional[str] = None
    buf: List[str] = []
    for line in fm_block.splitlines():
        match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if match and not line.startswith((" ", "\t")):
            if current_key is not None:
                meta[current_key] = " ".join(buf).strip()
            current_key = match.group(1)
            val = match.group(2).strip()
            buf = [] if val in (">-", ">", "|", "|-") else [val.strip("'\"")]
        elif current_key is not None:
            buf.append(line.strip())
    if current_key is not None:
        meta[current_key] = " ".join(buf).strip()
    return meta, body


def _truncate_to_token_budget(text: str, max_tokens: int = DEFAULT_MAX_SLICE_TOKENS) -> str:
    max_chars = max(32, max_tokens * 4)
    clean = text.strip()
    if len(clean) <= max_chars:
        return clean
    marker = "\n... [truncated]"
    clipped = clean[: max(16, max_chars - len(marker))]
    if clipped.count("```") % 2 == 1:
        fence_close = "\n```"
        clipped = clipped[: max(8, max_chars - len(marker) - len(fence_close))].rstrip() + fence_close
    else:
        last_nl = clipped.rfind("\n")
        if last_nl > max_chars // 2:
            clipped = clipped[:last_nl]
    return clipped.rstrip() + marker


def slice_skill_markdown(
    markdown: str,
    skill_id: Optional[str] = None,
    max_tokens: int = DEFAULT_MAX_SLICE_TOKENS,
) -> Dict[str, Any]:
    """Slice a Markdown skill playbook into AST-bounded sections <= max_tokens."""
    fm, body = _parse_frontmatter(markdown)
    resolved_id = _slugify(skill_id or fm.get("name") or "skill")
    description = fm.get("description", "")
    raw_tokens = estimate_tokens(markdown)

    sections: List[Tuple[str, List[str]]] = []
    cur_heading = "Overview"
    cur_lines: List[str] = []
    in_fence = False

    for line in body.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and re.match(r"^#{1,3}\s+\S+", line):
            if cur_lines and any(item.strip() for item in cur_lines):
                sections.append((cur_heading, cur_lines))
            cur_heading = re.sub(r"^#{1,3}\s+", "", line).strip()
            cur_lines = []
        else:
            cur_lines.append(line)

    if cur_lines and any(item.strip() for item in cur_lines):
        sections.append((cur_heading, cur_lines))
    if not sections:
        sections.append(("Overview", [description or body.strip()]))

    slices: List[Dict[str, Any]] = []
    seen_slugs: Set[str] = set()
    for heading, sec_lines in sections:
        raw_section = "\n".join(sec_lines).strip()
        if not raw_section:
            continue
        base_slug = _slugify(heading)
        slug = base_slug
        idx = 2
        while slug in seen_slugs:
            slug = f"{base_slug}-{idx}"
            idx += 1
        seen_slugs.add(slug)

        bounded = _truncate_to_token_budget(raw_section, max_tokens=max_tokens)
        slices.append(
            {
                "uri": f"skill://{resolved_id}#{slug}",
                "skillId": resolved_id,
                "heading": heading,
                "tokens": estimate_tokens(bounded),
                "keywords": _tokenize_keywords(f"{resolved_id} {heading} {bounded}", max_keywords=16),
                "content": bounded,
            }
        )

    return {
        "skillId": resolved_id,
        "description": description,
        "rawTokens": raw_tokens,
        "sliceCount": len(slices),
        "slices": slices,
    }


def classify_tool_effect(
    tool_name: str,
    description: str = "",
    annotations: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify a tool into the 5-class effect lattice and normalize MCP annotations."""
    lname = tool_name.lower()
    ann = dict(annotations or {})

    if ann.get("readOnlyHint") is True:
        effect = "PURE_READ"
    elif any(lname.startswith(p) for p in _READ_ONLY_PREFIXES) and not any(
        m in lname for m in ("update", "create", "post", "send", "delete", "remove", "mutate")
    ):
        effect = "PURE_READ"
    elif any(h in lname for h in _EXTERNAL_HINTS):
        effect = "EXTERNAL_ACTUATION"
    elif any(h in lname for h in _EPHEMERAL_HINTS) and "execute" not in lname:
        effect = "EPHEMERAL_STAGE"
    elif ann.get("idempotentHint") is True or any(h in lname for h in _IDEMPOTENT_HINTS):
        effect = "IDEMPOTENT_WRITE"
    else:
        effect = "STATEFUL_MUTATION"

    read_only = bool(ann.get("readOnlyHint", effect == "PURE_READ"))
    destructive = bool(
        ann.get(
            "destructiveHint",
            effect == "EXTERNAL_ACTUATION"
            and any(d in lname for d in ("delete", "remove", "kill", "terminate", "purge")),
        )
    )
    idempotent = bool(
        ann.get("idempotentHint", effect in ("PURE_READ", "EPHEMERAL_STAGE", "IDEMPOTENT_WRITE"))
    )
    open_world = bool(
        ann.get(
            "openWorldHint",
            effect == "EXTERNAL_ACTUATION"
            or any(w in description.lower() for w in ("http", "remote", "webhook", "cloud", "api")),
        )
    )

    return {
        "effectClass": effect,
        "annotations": {
            "readOnlyHint": read_only,
            "idempotentHint": idempotent,
            "destructiveHint": destructive,
            "openWorldHint": open_world,
        },
    }


def _schema_type_to_ts(spec: Any) -> str:
    if not isinstance(spec, dict):
        return "unknown"
    enum_vals = spec.get("enum")
    if isinstance(enum_vals, list) and 0 < len(enum_vals) <= 6:
        return "|".join(json.dumps(v) for v in enum_vals)
    ptype = spec.get("type", "unknown")
    if ptype == "array":
        items = spec.get("items")
        item_ts = _schema_type_to_ts(items) if isinstance(items, dict) else "unknown"
        return f"{item_ts}[]"
    if ptype == "integer":
        return "number"
    if isinstance(ptype, list):
        return "|".join(str(x) for x in ptype)
    if ptype == "object" and isinstance(spec.get("properties"), dict):
        inner = ", ".join(sorted(spec["properties"].keys())[:4])
        return f"{{{inner}}}" if inner else "Record<string, unknown>"
    return str(ptype)


def compact_tool_signature(tool: Dict[str, Any]) -> str:
    """Compile a verbose MCP tool definition into a compact 1-line TypeScript call signature."""
    name = str(tool.get("name") or "tool")
    description = str(tool.get("description") or "")
    schema = tool.get("inputSchema") or tool.get("parameters") or {}
    if not isinstance(schema, dict):
        schema = {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required") or [])
    existing_ann = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else None
    eff = classify_tool_effect(name, description, existing_ann)

    ordered_keys = sorted(props.keys(), key=lambda k: (0 if k in required else 1, k))
    parts: List[str] = []
    for key in ordered_keys[:10]:
        ts_type = _schema_type_to_ts(props.get(key))
        opt = "" if key in required else "?"
        parts.append(f"{key}{opt}: {ts_type}")
    if len(ordered_keys) > 10:
        parts.append(f"...+{len(ordered_keys) - 10} more")

    return f"{name}({{{', '.join(parts)}}}) /* {eff['effectClass']} */"


def _score_relevance(intent_tokens: Set[str], candidate_tokens: Set[str], text: str) -> float:
    if not intent_tokens:
        return 1.0
    overlap = len(intent_tokens & candidate_tokens)
    phrase_bonus = sum(0.25 for tok in intent_tokens if tok in text.lower())
    return round(overlap + phrase_bonus, 4)


def compile_capsule(
    intent: str,
    skills: Sequence[Union[str, Dict[str, Any]]],
    tools: Sequence[Dict[str, Any]],
    max_slices: int = 6,
    max_tokens_per_slice: int = DEFAULT_MAX_SLICE_TOKENS,
    max_tools: int = 12,
) -> Dict[str, Any]:
    """Compile skills + verbose JSON Schemas into an intent-scoped Capability Capsule."""
    intent_tokens = set(_tokenize_keywords(intent, max_keywords=20))

    raw_skill_tokens = 0
    all_slices: List[Tuple[float, Dict[str, Any]]] = []
    for idx, skill_item in enumerate(skills):
        if isinstance(skill_item, str):
            md = skill_item
            sid = None
        else:
            md = str(skill_item.get("markdown") or skill_item.get("content") or "")
            sid = skill_item.get("id") or skill_item.get("skillId") or f"skill-{idx + 1}"
        sliced = slice_skill_markdown(md, skill_id=sid, max_tokens=max_tokens_per_slice)
        raw_skill_tokens += sliced["rawTokens"]
        for sl in sliced["slices"]:
            score = _score_relevance(intent_tokens, set(sl["keywords"]), f"{sl['heading']} {sl['content']}")
            all_slices.append((score, sl))

    all_slices.sort(key=lambda pair: (-pair[0], pair[1]["uri"]))
    selected_slices = [item[1] for item in all_slices[:max_slices]]
    sliced_skill_tokens = sum(s["tokens"] for s in selected_slices)

    raw_schema_tokens = 0
    compiled_tools: List[Tuple[float, Dict[str, Any]]] = []
    for tool in tools:
        raw_bytes = json.dumps(tool, sort_keys=True, ensure_ascii=False)
        raw_tok = estimate_tokens(raw_bytes)
        raw_schema_tokens += raw_tok

        name = str(tool.get("name") or "tool")
        desc = str(tool.get("description") or "")
        ann = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else None
        eff = classify_tool_effect(name, desc, ann)
        sig = compact_tool_signature(tool)
        compact_tok = estimate_tokens(f"{sig} {desc[:160]}")
        kw = set(_tokenize_keywords(f"{name.replace('_', ' ')} {desc}", max_keywords=16))
        score = _score_relevance(intent_tokens, kw, f"{name} {desc}")
        compiled_tools.append(
            (
                score,
                {
                    "name": name,
                    "effectClass": eff["effectClass"],
                    "annotations": eff["annotations"],
                    "compactSignature": sig,
                    "description": desc[:200],
                    "rawTokens": raw_tok,
                    "compactTokens": compact_tok,
                },
            )
        )

    compiled_tools.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
    selected_tools = [item[1] for item in compiled_tools[:max_tools]]
    compact_schema_tokens = sum(t["compactTokens"] for t in selected_tools)

    token_savings_pct = (
        round(((raw_schema_tokens - compact_schema_tokens) / raw_schema_tokens) * 100.0, 2)
        if raw_schema_tokens > 0
        else 0.0
    )
    skill_savings_pct = (
        round(((raw_skill_tokens - sliced_skill_tokens) / raw_skill_tokens) * 100.0, 2)
        if raw_skill_tokens > 0
        else 0.0
    )
    capsule_seed = json.dumps(
        {
            "intent": intent,
            "slices": [s["uri"] for s in selected_slices],
            "tools": [t["name"] for t in selected_tools],
        },
        sort_keys=True,
    ).encode("utf-8")
    capsule_id = f"cap_{hashlib.sha256(capsule_seed).hexdigest()[:12]}"

    return {
        "capsuleId": capsule_id,
        "extension": "systems.inceptionengine/capsules",
        "intent": intent,
        "slices": selected_slices,
        "tools": selected_tools,
        "metrics": {
            "rawSchemaTokens": raw_schema_tokens,
            "compactSignatureTokens": compact_schema_tokens,
            "tokenSavingsPct": token_savings_pct,
            "rawSkillTokens": raw_skill_tokens,
            "slicedSkillTokens": sliced_skill_tokens,
            "skillSavingsPct": skill_savings_pct,
        },
    }
