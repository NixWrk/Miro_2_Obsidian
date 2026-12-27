"""Additional documented, read-only Miro board surfaces used in folder exports."""

from collections import Counter
from copy import deepcopy
from urllib.parse import quote

import requests


_TYPED = {
    "app_card": "app_cards", "card": "cards", "document": "documents",
    "embed": "embeds", "frame": "frames", "image": "images", "shape": "shapes",
    "sticky_note": "sticky_notes", "text": "texts", "tag": "tags",
    "member": "members", "board_member": "members",
}
_GENERIC = {
    "app_card", "card", "document", "embed", "frame", "image", "shape",
    "sticky_note", "text", "preview", "doc_format", "data_table_format",
}


def collect_public_reads(*, items, stable, experimental, use_experimental, pages, get, log):
    """Keep distinct endpoint variants for the existing REST deduplicator.

    An unavailable supplemental read is evidence, never a substitute for
    a failed primary collection. Do not ignore partial pages or bad identities.
    """
    evidence = {"frame_members": {}, "item_tags": {}, "unavailable": []}
    counts = Counter()

    def optional(label, call):
        try:
            return call()
        except requests.HTTPError as error:
            status = getattr(error.response, "status_code", None)
            if status not in {403, 404, 405, 501}:
                raise
            evidence["unavailable"].append({"source": label, "status": status})
            return None

    if use_experimental:
        # Stable items have a wider documented type list and can also add
        # fields, e.g. ai. They must never replace a failed experimental run.
        pages(f"{stable}/items", "item", "items(v2-supplement)")
        pages(f"{experimental}/code_widgets", "code", "code_widgets(v2-experimental)")
        accessibility = optional("accessibility", lambda: get(f"{experimental}/accessibility-check"))
        if accessibility is not None:
            if (not isinstance(accessibility.get("truncated"), bool)
                    or not isinstance(accessibility.get("results"), list)
                    or any(type(accessibility.get(k)) is not int or accessibility[k] < 0
                           for k in ("checkedCount", "failedCount", "skippedCount"))):
                raise RuntimeError("The accessibility check returned malformed results.")
            evidence["accessibility"] = accessibility
            counts["accessibility"] += 1

    # A nested frame can be discovered only while walking another frame.
    for item in items:
        if item.get("type") != "frame":
            continue
        frame_id = str(item.get("id") or "")
        if not frame_id or frame_id in evidence["frame_members"]:
            continue
        first = len(items)
        pages(f"{stable}/items", "item", f"frame_members:{frame_id}",
              query_params={"parent_item_id": frame_id})
        if any(not x.get("id") for x in items[first:]):
            raise RuntimeError("The frame returned a child without an ID.")
        evidence["frame_members"][frame_id] = [str(x["id"]) for x in items[first:]]

    seen = set()
    for item in list(items):
        kind = item.get("type")
        key = str(item.get("id") or "")
        if not key or (kind, key) in seen:
            continue
        seen.add((kind, key))
        if key in {".", ".."}:
            raise RuntimeError("Invalid REST item ID.")
        encoded = quote(key, safe="")

        def detail(base, collection, label, *, content_type=None):
            source = f"{label}:{key}"
            params = {"textContentType": content_type} if content_type else None
            record = optional(source, lambda: get(f"{base}/{collection}/{encoded}", params))
            if record is None:
                return
            if str(record.get("id") or "") != key or record.get("type", kind) != kind:
                raise RuntimeError(f"{label} endpoint returned a different item ID or type.")
            counts[label] += 1
            variant = {**record, "type": kind, "source": source}
            if content_type:
                data = record.get("data")
                if (not isinstance(data, dict) or data.get("contentType") != content_type
                        or not isinstance(data.get("content"), str)):
                    raise RuntimeError(f"Invalid document representation: {content_type}.")
                # Preserve the exact response separately. Expose both forms
                # without mixing content and contentType across representations.
                evidence.setdefault("docs", {}).setdefault(key, {})[content_type] = record
                variant = deepcopy(variant)
                variant["data"][content_type] = data["content"]
                # The generic item can already contain content in another
                # format. Project only named values into the shared data map.
                for field in ("content", "contentType", "contentVersion"):
                    variant["data"].pop(field, None)
            items.append(variant)

        if kind in _GENERIC:
            detail(stable, "items", "item_detail")
        # The experimental GenericItem contract exposes shape and mindmap data.
        if use_experimental and kind in {"shape", "mindmap_node"}:
            detail(experimental, "items", "experimental_item_detail")
        if kind in _TYPED:
            detail(stable, _TYPED[kind], f"{kind}_detail")
        if kind == "shape" and use_experimental:
            detail(experimental, "shapes", "experimental_shape_detail")
        if kind == "code" and use_experimental:
            detail(experimental, "code_widgets", "code_detail")
        if kind == "doc_format":
            for content_type in ("html", "markdown"):
                detail(stable, "docs", f"doc_{content_type}", content_type=content_type)
        if kind in {"card", "sticky_note", "app_card"}:
            source = f"item_tags:{key}"
            result = optional(source, lambda: get(f"{stable}/items/{encoded}/tags"))
            if result is not None:
                tags = result.get("tags")
                if not isinstance(tags, list) or any(
                    not isinstance(t, dict) or not t.get("id") or t.get("type", "tag") != "tag"
                    for t in tags
                ):
                    raise RuntimeError("The item tags endpoint returned malformed tags.")
                counts["item_tags"] += 1
                evidence["item_tags"][key] = result
                items.extend({**t, "type": "tag", "source": source} for t in tags)
                items.append({"id": key, "type": kind, "tagIds": [str(t["id"]) for t in tags], "source": source})
        if len(seen) % 25 == 0:
            log(f"REST details checked: {len(seen)}")

    evidence["captured"] = dict(sorted(counts.items()))
    return evidence
