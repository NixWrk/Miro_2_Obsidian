"""Collect and validate independent Miro MCP evidence for a single board.

MCP tool outputs are untrusted observations, not editable REST / Web SDK items.
Preserve the observations and their binding without executing response content.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from miro2obsidian.miro_mcp_client import ENDPOINT, PROTOCOLS, READ_TOOLS, MiroMcpError, ToolFailure
from scripts.miro_export_bundle import asset_inventory, sidecar_path
from scripts.sdk_originals import decode_original

SCHEMA = "miro_mcp_reads_v1"
DEFAULT_CALLS = 40
MAX_TOTAL_BYTES = 128 * 1024 * 1024
BOARD_READS = ("canvas_search", "comment_list_comments", "board_get_space", "content_item_list_roles")
CONTENT_READS = {"canvas_search", "comment_list_comments", "canvas_read_as_svg", "image_get_data"}
_PRIVATE = re.compile(r"(?:authorization|password|access[_-]?token|refresh[_-]?token|client[_-]?secret|cookie|api[_-]?key)$", re.I)
_SIGNED = re.compile(r'(https?://[^\s"<>?]+)\?[^"\s<>]*(?:signature|token|credential|key-pair-id|x-amz-|sig=)[^"\s<>]*', re.I)
_SVG_ID = re.compile(r"""\bdata-miro-id\s*=\s*['"]([a-zA-Z0-9_=-]{1,128})['"]""")
_BOARD_KEYS = {"boardid", "boardurl", "boardlink", "board", "boardidorurl", "boardurlorid"}
_ROLE_KEYS = {"contentitemid", "contentitemurl", "contentid", "resourceid", "itemid", "id"}
_CURSOR_KEYS = {"cursor", "pagecursor", "pagetoken", "continuationtoken", "after"}


def _key(value: str) -> str:
    return value.replace("_", "").replace("-", "").lower()


def _encoded(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _clean(value):
    if isinstance(value, dict):
        return {key: _clean(v) for key, v in value.items() if key != "_meta" and not _PRIVATE.search(key)}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, str):
        text = _SIGNED.sub(r"\1", value)
        return re.sub(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+", "Bearer [redacted]", text)
    return value


def _observation(result: dict) -> dict:
    kept = {}
    if isinstance(result.get("structuredContent"), dict) and result["structuredContent"]:
        kept["structuredContent"] = _clean(result["structuredContent"])
    blocks = []
    content = result.get("content") or []
    if not isinstance(content, list):
        raise ToolFailure("Invalid MCP response content.")
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
            value = block["text"]
            # Some tools return the structured result as serialized JSON in a text block.
            if value.lstrip().startswith(("{", "[")):
                try:
                    value = json.loads(value)
                except ValueError:
                    pass
            blocks.append({"type": "text", "value": _clean(value)})
        elif block.get("type") == "image" and isinstance(block.get("data"), str):
            blocks.append({"type": "image", "mimeType": block.get("mimeType"), "data": block["data"]})
    if blocks:
        kept["content"] = blocks
    if not kept:
        raise ToolFailure("No readable MCP content.")
    return kept


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)
    elif isinstance(value, str) and "data-miro-id" in value:
        for id_ in _SVG_ID.findall(value):
            yield {"itemId": id_}


def _reference(value) -> str:
    if isinstance(value, str) and value.startswith("https://miro.com/app/board/"):
        return unquote(urlsplit(value).path.split("/")[3])
    return unquote(str(value))


def _id(value):
    return str(value) if isinstance(value, (int, str)) and re.fullmatch(r"[a-zA-Z0-9_=-]{1,128}", str(value)) else None


def _inspect(result, tool, board_id):
    items, images, comments = set(), set(), set()
    for entry in _walk(result):
        for key in ("boardId", "board_id", "boardUrl", "board_url"):
            if entry.get(key) and _reference(entry[key]) != board_id:
                raise ValueError("Miro MCP returned a different board.")
        if isinstance(entry.get("board"), dict) and entry["board"].get("id"):
            if _reference(entry["board"]["id"]) != board_id:
                raise ValueError("Miro MCP returned a different board.")
        if tool not in CONTENT_READS:
            continue
        item_id = _id(entry.get("itemId") or entry.get("item_id") or entry.get("widgetId"))
        kind = str(entry.get("type") or entry.get("itemType") or "").lower()
        if tool == "comment_list_comments":
            comment_id = _id(entry.get("commentId") or entry.get("comment_id"))
            if not comment_id and any(k in entry for k in ("text", "message", "replies", "replyCount")):
                comment_id = _id(entry.get("id"))
            if comment_id:
                comments.add(comment_id)
        elif kind and kind not in {"image_block", "board", "user", "member", "space"}:
            item_id = item_id or _id(entry.get("id"))
        if item_id and item_id != board_id:
            items.add(item_id)
            if kind == "image":
                images.add(item_id)
    return items, images, comments


def _arguments(tool, schema, board_id, *, ids=(), cursor=None, resolved=None):
    """Match published parameter names. Never issue an unscoped workspace query."""
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        return None
    required = schema.get("required", [])
    args, bound, targeted, paged = {}, False, False, False
    url = f"https://miro.com/app/board/{board_id}/"
    for name, spec in props.items():
        key = _key(name)
        if not isinstance(spec, dict):
            continue
        if (key in _BOARD_KEYS or (tool == "content_item_list_roles" and key in _ROLE_KEYS)
                or (tool == "board_get_space" and key in {"id", "url"})):
            args[name] = url if "url" in key or "link" in key or spec.get("format") == "uri" else board_id
            bound = True
        elif tool == "content_item_list_roles" and key in {"contentitemtype", "contenttype", "type", "resourcetype"}:
            args[name] = next((v for v in spec.get("enum", []) if str(v).lower() == "board"), "board")
        elif ids and key in {"itemids", "ids", "widgetids", "imageids"}:
            args[name] = list(ids)
            targeted = True
        elif ids and len(ids) == 1 and key in {"itemid", "imageid", "imageitemid", "widgetid"}:
            args[name] = ids[0]
            targeted = True
        elif cursor and key in _CURSOR_KEYS:
            args[name] = cursor
            paged = True
        elif tool == "comment_list_comments" and key in {"resolved", "isresolved"} and resolved is not None:
            args[name] = resolved
        elif tool == "canvas_search" and key == "mode" and "overview" in spec.get("enum", ["overview"]):
            args[name] = "overview"
        elif tool == "canvas_search" and key in {"query", "searchquery"} and name in required:
            args[name] = "*" if spec.get("minLength") else ""
        elif name in required and key in {"limit", "pagesize"}:
            args[name] = min(50, spec.get("maximum", 50))
    if not bound or (ids and not targeted) or (cursor and not paged) or set(required) - args.keys():
        return None
    return args


def _continuation(result):
    for entry in _walk(result):
        for key in ("nextCursor", "next_cursor", "nextPageToken", "next_page_token", "continuationToken"):
            if entry.get(key):
                return str(entry[key]), True
    return None, any(rec.get("hasMore") or rec.get("has_more") or rec.get("truncated")
                     or rec.get("hasNextPage") for rec in _walk(result))


def _derived_files(capture):
    """Use only internally generated filenames. Never open or execute returned SVG."""
    for index, call in enumerate(capture["calls"], 1):
        tool, result = call["tool"], call["result"]
        stem = f"mcp-{index:04d}-{tool}"
        for n, block in enumerate(result.get("content", []), 1):
            if block["type"] == "image":
                try:
                    suffix, raw = decode_original(f"data:{block['mimeType']};base64,{block['data']}")
                except ValueError:
                    raise ValueError("Invalid Miro MCP image encoding or signature.") from None
                if suffix == "svg":
                    suffix = "svg.txt"
                yield f"{stem}-{n}.{suffix}", raw
            elif tool == "canvas_read_as_svg":
                value = block["value"]
                if isinstance(value, str) and "<svg" in value:
                    yield f"{stem}-{n}.svg.txt", value.encode("utf-8")
        if tool == "comment_list_comments":
            yield stem + ".txt", json.dumps(result, indent=2, ensure_ascii=False).encode("utf-8")
        if tool == "canvas_read_as_svg":
            svg = result.get("structuredContent", {}).get("svg")
            if isinstance(svg, str) and "<svg" in svg:
                yield stem + ".svg.txt", svg.encode("utf-8")


def _files(capture):
    return {name: {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in _derived_files(capture)}


def materialize(capture, staged_path: Path):
    root = sidecar_path(staged_path)
    for name, content in _derived_files(capture):
        root.mkdir(exist_ok=True)
        with (root / name).open("xb") as file:
            file.write(content)
    return verify_files(capture, staged_path)


def verify_files(capture, path: Path):
    records = [{"local_name": name} for name in capture["files"]]
    try:
        actual = asset_inventory(records, path)
    except (RuntimeError, OSError):
        raise ValueError("Miro MCP sidecar file is missing or unsafe.") from None
    if actual != capture["files"]:
        raise ValueError("Miro MCP sidecar file size or checksum mismatch.")
    return records


def _report(capture, board_id):
    calls, issues = capture.get("calls"), capture.get("issues")
    if not isinstance(calls, list) or not isinstance(issues, list):
        raise ValueError("Miro MCP observations or coverage details are missing.")
    if not all(isinstance(issue, dict) and issue.get("tool") in READ_TOOLS
               and issue.get("reason") in {"unavailable", "unsupported_input", "failed", "pagination", "budget", "size"}
               for issue in issues):
        raise ValueError("Invalid Miro MCP issue.")
    items, comments, counts = set(), set(), Counter()
    for call in calls:
        if not isinstance(call, dict) or call.get("tool") not in READ_TOOLS:
            raise ValueError("Invalid Miro MCP tool.")
        tool = call["tool"]
        args, result = call.get("arguments"), call.get("result")
        if (not isinstance(args, dict) or not isinstance(result, dict)
                or not (isinstance(result.get("structuredContent"), dict) or
                        (isinstance(result.get("content"), list) and result["content"]))):
            raise ValueError("Invalid Miro MCP observation.")
        bindings = [v for k, v in args.items()
                    if _key(k) in _BOARD_KEYS or (tool == "content_item_list_roles" and _key(k) in _ROLE_KEYS)
                    or (tool == "board_get_space" and _key(k) in {"id", "url"})]
        if not bindings or any(_reference(v) != board_id for v in bindings):
            raise ValueError("Invalid Miro MCP board binding.")
        found, _, threads = _inspect(result, tool, board_id)
        items.update(found)
        comments.update(threads)
        counts[tool] += 1
    if not CONTENT_READS.intersection(counts):
        raise ValueError("Miro MCP returned no readable board content. Check team access and supported tools.")
    return {"successful_calls": len(calls), "by_tool": dict(counts), "limitations": len(issues),
            "observed_item_ids": sorted(items), "observed_comment_ids": sorted(comments),
            "board_complete": False}


def capture_mcp(client, board_id, *, items=(), max_calls=DEFAULT_CALLS, logger=None):
    """Collect a separate, bounded set of read observations for one board."""
    if not 1 <= max_calls <= 1000:
        raise ValueError("Miro MCP call limit must be between 1 and 1000.")
    calls, issues = [], []
    known = {str(i["id"]) for i in items if i.get("id") and i.get("type") != "board"}
    images = {str(i["id"]) for i in items if i.get("id") and i.get("type") == "image"}
    attempts, total = 0, 0
    started = datetime.now(timezone.utc)

    def issue(tool, reason):
        issues.append({"tool": tool, "reason": reason})

    def read(tool, ids=(), resolved=None):
        nonlocal attempts, total
        schema = client.tools.get(tool)
        if not schema:
            issue(tool, "unavailable")
            return False
        seen, cursor = set(), None
        while True:
            if total > MAX_TOTAL_BYTES:
                issue(tool, "size")
                return False
            if attempts >= max_calls:
                issue(tool, "budget")
                return False
            args = _arguments(tool, schema, board_id, ids=ids, cursor=cursor, resolved=resolved)
            if args is None:
                issue(tool, "pagination" if cursor else "unsupported_input")
                return False
            attempts += 1
            if logger:
                logger(f"Miro MCP {attempts}/{max_calls} · {tool}")
            try:
                result = _observation(client.call(tool, args))
            except ToolFailure:
                issue(tool, "failed")
                return False
            found, more_images, _ = _inspect(result, tool, board_id)
            known.update(found)
            images.update(more_images)
            request = {"tool": tool, "arguments": args, "result": result}
            total += len(_encoded(request))
            if total > MAX_TOTAL_BYTES:
                issue(tool, "size")
                return False
            calls.append(request)
            cursor, more = _continuation(result)
            if not more:
                return True
            if not cursor or cursor in seen or len(cursor) > 4096:
                issue(tool, "pagination")
                return False
            seen.add(cursor)

    for name in BOARD_READS:
        props = client.tools.get(name, {}).get("properties", {})
        if name == "comment_list_comments" and any(_key(k) in {"resolved", "isresolved"} for k in props):
            for flag in (False, True):
                read(name, resolved=flag)
        else:
            read(name)

    svg = "canvas_read_as_svg"
    props = client.tools.get(svg, {}).get("properties", {})
    targets = sorted(known)
    id_spec = next((v for k, v in props.items() if _key(k) in {"itemids", "ids", "widgetids"}), None)
    if targets and isinstance(id_spec, dict):
        batch = max(1, min(25, int(id_spec.get("maxItems", 25))))
        for start in range(0, len(targets), batch):
            if not read(svg, ids=targets[start:start + batch]) and (attempts >= max_calls or total > MAX_TOTAL_BYTES):
                break
    else:
        read(svg)
    for image_id in sorted(images):
        if not read("image_get_data", ids=[image_id]) and issues[-1]["reason"] != "failed":
            break
    capture = {
        "source_surface": "miro_mcp", "schema_version": SCHEMA, "endpoint": ENDPOINT,
        "protocol": client.protocol, "board_id": board_id,
        "started_at": started.isoformat(), "exported_at": datetime.now(timezone.utc).isoformat(),
        "calls": calls, "issues": issues, "attempts": attempts, "call_limit": max_calls,
    }
    try:
        capture["coverage"] = _report(capture, board_id)
    except ValueError as exc:
        raise MiroMcpError(str(exc)) from None
    capture["files"] = _files(capture)
    capture["sha256"] = hashlib.sha256(_encoded(capture)).hexdigest()
    return capture


def validate_capture(capture: Any, board_id: str) -> datetime:
    if (not isinstance(capture, dict) or capture.get("schema_version") != SCHEMA
            or capture.get("source_surface") != "miro_mcp" or capture.get("board_id") != board_id
            or capture.get("protocol") not in PROTOCOLS or capture.get("endpoint") != ENDPOINT):
        raise ValueError("Invalid Miro MCP source or board ID.")
    expected = hashlib.sha256(_encoded({k: v for k, v in capture.items() if k != "sha256"})).hexdigest()
    if expected != capture.get("sha256"):
        raise ValueError("Miro MCP evidence checksum mismatch.")
    start = datetime.fromisoformat(str(capture.get("started_at")))
    end = datetime.fromisoformat(str(capture.get("exported_at")))
    if not start.tzinfo or not end.tzinfo or end < start or end > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("Invalid Miro MCP timestamps.")
    if (capture.get("coverage") != _report(capture, board_id)
            or type(capture.get("attempts")) is not int or type(capture.get("call_limit")) is not int
            or not len(capture["calls"]) <= capture["attempts"] <= capture["call_limit"] <= 1000):
        raise ValueError("Miro MCP coverage does not match the recorded observations.")
    try:
        if capture.get("files") != _files(capture):
            raise ValueError("Miro MCP file evidence mismatch.")
    except (TypeError, KeyError, AttributeError):
        raise ValueError("Malformed Miro MCP file evidence.") from None
    return end


def linkage(capture, payload):
    """Cross-reference IDs without treating a search result as a canonical item."""
    report = capture["coverage"]
    return {
        "source": "source_metadata.miro_mcp", "sha256": capture["sha256"],
        "exported_at": capture["exported_at"], "strategy": "independent_read_evidence",
        **{
            f"{kind}_ids_only_in_mcp": sorted(
                set(report[f"observed_{kind}_ids"]) - {str(row["id"]) for row in payload[collection] if row.get("id")}
            ) for kind, collection in (("item", "items"), ("comment", "comments"))
        },
    }
