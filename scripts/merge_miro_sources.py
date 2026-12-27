from __future__ import annotations

import argparse
import math
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"

from scripts.miro_capability_probe import iter_items, load_json, normalize_item_type  # noqa: E402
from scripts.sdk_originals import image_originals, save_originals, validate_originals  # noqa: E402
from scripts.miro_export_bundle import (  # noqa: E402
    asset_inventory,
    copy_referenced_sidecar,
    protect_input_file,
    publish_staged_bundle,
    staged_export_path,
)
from scripts.miro_rest_export_board import (  # noqa: E402
    download_export_assets,
    image_preview_count,
    stable_enrichment_items,
    summarize_export_asset_requirements,
    validate_asset_counts,
    validate_export_assets,
    validate_optional_export_assets,
    validate_rest_payload_integrity,
    write_json,
)


CANONICAL_SCHEMA_VERSION = 1
CANONICAL_EXPORTER_VERSION = "miro2obs-merge-2"
WEBSDK_SCHEMA_VERSION = 1
WEBSDK_EXPORTER_VERSION = "20260727-complete-json"
WEBSDK_CAPTURE_PROFILE = "maximum_board_v1"
WEBSDK_ITEM_SCOPE = "api_exposed_board_items"
WEBSDK_COMMENT_SCOPE = "api_exposed_board_comments"
WEBSDK_COVERAGE_BASIS = "miro.board.get_api_surface"
WEBSDK_KNOWN_LIMITATIONS = (
    "unsupported_item_details_unavailable",
    "unsupported_parent_children_not_enumerated",
    "comment_content_unavailable",
)
WEBSDK_JSON_PRESERVING_MARKER_KINDS = {
    "undefined",
    "non_finite_number",
    "bigint",
    "invalid_date",
}
CANONICAL_COVERAGE_BASIS = "rest_plus_web_sdk_union"
CANONICAL_KNOWN_LIMITATIONS = (
    "public_api_exposed_data_only",
    "unsupported_parent_children_not_enumerated",
)
DEFAULT_MAX_SOURCE_AGE_HOURS = 24.0
DEFAULT_MAX_SOURCE_SKEW_MINUTES = 60.0
_EMPTY_VALUES = (None, "", [], {})


def _first_nonempty(*values: Any) -> Any:
    for value in values:
        if value not in _EMPTY_VALUES:
            return value
    return None


def _nested(item: dict[str, Any], *keys: str) -> Any:
    current: Any = item
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _websdk_position(item: dict[str, Any]) -> dict[str, Any] | None:
    if isinstance(item.get("position"), dict):
        return deepcopy(item["position"])
    x = _first_nonempty(item.get("x"), _nested(item, "bounds", "x"))
    y = _first_nonempty(item.get("y"), _nested(item, "bounds", "y"))
    if x is None or y is None:
        return None
    return {"x": x, "y": y}


def _websdk_geometry(item: dict[str, Any]) -> dict[str, Any] | None:
    if isinstance(item.get("geometry"), dict):
        return deepcopy(item["geometry"])
    width = _first_nonempty(item.get("width"), _nested(item, "bounds", "width"))
    height = _first_nonempty(item.get("height"), _nested(item, "bounds", "height"))
    if width is None or height is None:
        return None
    return {"width": width, "height": height}


def _websdk_title(item: dict[str, Any]) -> str:
    value = _first_nonempty(
        item.get("title"),
        item.get("content"),
        item.get("plainText"),
        _nested(item, "data", "title"),
        _nested(item, "text", "content"),
        _nested(item, "shape", "content"),
        _nested(item, "sticky_note", "content"),
    )
    return str(value or "")


def _normalized_data(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data")
    if not isinstance(data, dict):
        data = {}
        item["data"] = data
    return data


def normalize_websdk_item(item: dict[str, Any]) -> dict[str, Any]:
    normalized = deepcopy(item)
    normalized["id"] = str(item.get("id"))
    normalized["type"] = normalize_item_type(item)
    normalized["source"] = str(item.get("source") or "web_sdk")
    normalized["source_surfaces"] = list(
        dict.fromkeys([*(item.get("source_surfaces") or []), "web_sdk"])
    )

    position = _websdk_position(item)
    geometry = _websdk_geometry(item)
    if position and not isinstance(normalized.get("position"), dict):
        normalized["position"] = position
    if geometry and not isinstance(normalized.get("geometry"), dict):
        normalized["geometry"] = geometry

    title = _websdk_title(item)
    if title:
        normalized.setdefault("title", title)
        _normalized_data(normalized).setdefault("title", title)

    item_type = normalized["type"]
    if item_type == "text":
        content = _first_nonempty(
            item.get("content"), _nested(item, "text", "content"), title
        )
        _normalized_data(normalized).setdefault("content", str(content or ""))
    elif item_type == "shape":
        data = _normalized_data(normalized)
        data.setdefault(
            "content",
            str(
                _first_nonempty(
                    item.get("content"), _nested(item, "shape", "content"), title
                )
                or ""
            ),
        )
        shape = _first_nonempty(item.get("shape"), _nested(item, "shape", "shape"))
        if shape:
            data.setdefault("shape", shape)
    elif item_type == "sticky_note":
        _normalized_data(normalized).setdefault(
            "content",
            str(
                _first_nonempty(
                    item.get("content"), _nested(item, "sticky_note", "content"), title
                )
                or ""
            ),
        )
    elif item_type == "image":
        image_url = _first_nonempty(
            item.get("imageUrl"), item.get("url"), _nested(item, "data", "imageUrl")
        )
        if image_url:
            _normalized_data(normalized).setdefault("imageUrl", str(image_url))
    elif item_type == "document":
        document_url = _first_nonempty(
            item.get("documentUrl"),
            item.get("url"),
            _nested(item, "data", "documentUrl"),
        )
        if document_url:
            _normalized_data(normalized).setdefault(
                "documentUrl", str(document_url)
            )
    elif item_type in {"card", "app_card", "preview", "embed"}:
        data = _normalized_data(normalized)
        for key in ("title", "description", "url", "html", "previewUrl", "fields"):
            value = _first_nonempty(item.get(key), _nested(item, "data", key))
            if value not in _EMPTY_VALUES:
                data.setdefault(key, deepcopy(value))

    return normalized


def source_board_id(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    board = payload.get("board") if isinstance(payload.get("board"), dict) else {}
    for key in ("id", "boardId", "board_id"):
        value = str(board.get(key) or payload.get(key) or "").strip()
        if value:
            return value
    url = str(board.get("url") or board.get("appUrl") or "").strip()
    if "/board/" in url:
        return url.split("/board/", 1)[1].split("/", 1)[0].split("?", 1)[0]
    return ""


def parse_exported_at(value: Any, *, source_label: str = "Web SDK") -> datetime:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{source_label} export is missing exported_at")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Invalid {source_label} exported_at: {text}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{source_label} exported_at must include a timezone")
    return parsed.astimezone(timezone.utc)


def _finite_limit(value: Any, *, label: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
    ):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def _nonnegative_int(value: Any, *, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def _validate_comment_list(
    payload: dict[str, Any], *, source_label: str
) -> list[dict[str, Any]]:
    comments = payload.get("comments")
    if not isinstance(comments, list) or any(
        not isinstance(comment, dict) for comment in comments
    ):
        raise ValueError(f"{source_label} export comments must be a list of objects")
    seen_ids: set[str] = set()
    for index, comment in enumerate(comments):
        comment_id = str(comment.get("id") or "").strip()
        if not comment_id:
            raise ValueError(f"{source_label} comment #{index} is missing id")
        if comment_id in seen_ids:
            raise ValueError(
                f"{source_label} export contains duplicate comment id: {comment_id}"
            )
        seen_ids.add(comment_id)
    return comments


def _validate_item_list(
    payload: dict[str, Any], *, source_label: str
) -> list[dict[str, Any]]:
    items = payload.get("items")
    if not isinstance(items, list):
        raise ValueError(f"{source_label} export items must be a list")
    seen_ids: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"{source_label} item #{index} must be an object")
        item_id = str(item.get("id") or "").strip()
        item_type = str(item.get("type") or "").strip()
        if not item_id or not item_type:
            raise ValueError(f"{source_label} item #{index} is missing id or type")
        if item_id in seen_ids:
            raise ValueError(
                f"{source_label} export contains duplicate item id: {item_id}"
            )
        seen_ids.add(item_id)
    return items


def _validate_serialization_annotations(
    value: Any, *, label: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    issues = value.get("issues")
    if not isinstance(issues, list):
        raise ValueError(f"{label}.issues must be a list")
    errors = value.get("errors", issues)
    if not isinstance(errors, list):
        raise ValueError(f"{label}.errors must be a list")
    if errors:
        raise ValueError(f"{label} must contain no serialization errors")
    for index, issue in enumerate(issues):
        if not isinstance(issue, dict):
            raise ValueError(f"{label}.issues[{index}] must be an object")
        kind = str(issue.get("kind") or "").strip()
        path = str(issue.get("path") or "").strip()
        if not path:
            raise ValueError(f"{label}.issues[{index}].path is required")
        if kind not in WEBSDK_JSON_PRESERVING_MARKER_KINDS:
            raise ValueError(
                f"{label}.issues[{index}].kind is not JSON-preserving: {kind!r}"
            )
    return issues, errors


def validate_websdk_export(
    payload: Any,
    *,
    expected_board_id: str | None = None,
    max_age_hours: float = DEFAULT_MAX_SOURCE_AGE_HOURS,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Web SDK export must be a JSON object")
    max_age_hours = _finite_limit(max_age_hours, label="max_age_hours")
    if payload.get("source_surface") != "web_sdk":
        raise ValueError("Web SDK export source_surface must be 'web_sdk'")
    if payload.get("export_scope") != "board":
        raise ValueError("Web SDK export_scope must be 'board'")
    if payload.get("schema_version") != WEBSDK_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported Web SDK schema_version: {payload.get('schema_version')!r}"
        )
    if payload.get("exporter_version") != WEBSDK_EXPORTER_VERSION:
        raise ValueError(
            f"Unsupported Web SDK exporter_version: {payload.get('exporter_version')!r}"
        )
    if payload.get("capture_profile") != WEBSDK_CAPTURE_PROFILE:
        raise ValueError(
            f"Unsupported Web SDK capture_profile: {payload.get('capture_profile')!r}"
        )
    items = _validate_item_list(payload, source_label="Web SDK")
    summary = payload.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("Web SDK export is missing summary")
    summary_total = _nonnegative_int(
        summary.get("total"), label="Web SDK summary.total"
    )
    if summary_total != len(items):
        raise ValueError("Web SDK summary.total does not match items length")
    by_type = summary.get("by_type")
    if not isinstance(by_type, dict):
        raise ValueError("Web SDK summary.by_type must be an object")
    expected_by_type: dict[str, int] = {}
    for item in items:
        item_type = str(item["type"])
        expected_by_type[item_type] = expected_by_type.get(item_type, 0) + 1
    normalized_by_type = {
        str(key): _nonnegative_int(
            value, label=f"Web SDK summary.by_type.{key}"
        )
        for key, value in by_type.items()
    }
    if normalized_by_type != expected_by_type:
        raise ValueError("Web SDK summary.by_type does not match items")

    completeness = payload.get("completeness")
    item_completeness = (
        completeness.get("items") if isinstance(completeness, dict) else None
    )
    if not isinstance(completeness, dict) or completeness.get("complete") is not True:
        raise ValueError("Web SDK completeness.complete must be true")
    if completeness.get("capture_complete") is not True:
        raise ValueError("Web SDK completeness.capture_complete must be true")
    if completeness.get("board_complete") is not False:
        raise ValueError("Web SDK completeness.board_complete must be false")
    if completeness.get("coverage_basis") != WEBSDK_COVERAGE_BASIS:
        raise ValueError(
            f"Web SDK completeness.coverage_basis must be {WEBSDK_COVERAGE_BASIS}"
        )
    if completeness.get("known_limitations") != list(WEBSDK_KNOWN_LIMITATIONS):
        raise ValueError("Web SDK completeness.known_limitations is unsupported")
    if (
        not isinstance(item_completeness, dict)
        or item_completeness.get("complete") is not True
    ):
        raise ValueError("Web SDK completeness.items.complete must be true")
    for field in ("raw_count", "serialized_count"):
        value = item_completeness.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value != len(items):
            raise ValueError(
                f"Web SDK completeness.items.{field} must match items length"
            )
    serialization_errors = item_completeness.get("serialization_errors")
    if not isinstance(serialization_errors, list) or serialization_errors:
        raise ValueError(
            "Web SDK completeness.items.serialization_errors must be an empty list"
        )
    serialization = completeness.get("serialization")
    if not isinstance(serialization, dict) or serialization.get("complete") is not True:
        raise ValueError("Web SDK serialization must be complete")
    _validate_serialization_annotations(
        serialization, label="Web SDK completeness.serialization"
    )

    provenance = payload.get("provenance")
    read_enrichment = provenance.get("read_enrichment") if isinstance(provenance, dict) else None
    if read_enrichment is not None:
        if not isinstance(read_enrichment, dict) or read_enrichment.get("revision") != "20261006-read-enrichment":
            raise ValueError("Web SDK read enrichment revision is unsupported")
        if read_enrichment.get("complete") is not True or read_enrichment.get("errors") != []:
            raise ValueError("Web SDK additional reads must be complete")
        outcomes = read_enrichment.get("outcomes")
        if not isinstance(outcomes, list) or any(
            not isinstance(outcome, dict) or outcome.get("status") not in {"captured", "unavailable"}
            or not isinstance(outcome.get("method"), str)
            for outcome in outcomes
        ):
            raise ValueError("Web SDK additional read outcomes are malformed or failed")
        validate_originals(read_enrichment, items)
    item_provenance = provenance.get("items") if isinstance(provenance, dict) else None
    if not isinstance(item_provenance, dict):
        raise ValueError("Web SDK provenance.items is required")
    if item_provenance.get("method") != "miro.board.get":
        raise ValueError("Web SDK provenance.items.method must be miro.board.get")
    if item_provenance.get("scope") != WEBSDK_ITEM_SCOPE:
        raise ValueError(f"Web SDK provenance.items.scope must be {WEBSDK_ITEM_SCOPE}")
    for field in ("raw_count", "serialized_count"):
        value = item_provenance.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value != len(items):
            raise ValueError(
                f"Web SDK provenance.items.{field} must match items length"
            )
    serialization_provenance = provenance.get("serialization")
    provenance_issues, provenance_errors = _validate_serialization_annotations(
        serialization_provenance, label="Web SDK provenance.serialization"
    )
    issue_count = _nonnegative_int(
        serialization_provenance.get("issue_count"),
        label="Web SDK provenance.serialization.issue_count",
    )
    if issue_count != len(provenance_issues):
        raise ValueError(
            "Web SDK provenance.serialization.issue_count must match issues"
        )
    error_count = _nonnegative_int(
        serialization_provenance.get("error_count", len(provenance_errors)),
        label="Web SDK provenance.serialization.error_count",
    )
    if error_count != len(provenance_errors):
        raise ValueError(
            "Web SDK provenance.serialization.error_count must match errors"
        )
    comments: list[dict[str, Any]] = []
    if "comments" in payload:
        comments = _validate_comment_list(payload, source_label="Web SDK")
        comment_completeness = completeness.get("comments")
        comment_provenance = provenance.get("comments")
        if (
            not isinstance(comment_completeness, dict)
            or comment_completeness.get("complete") is not True
        ):
            raise ValueError(
                "Web SDK completeness.comments.complete must be true when comments are present"
            )
        if not isinstance(comment_provenance, dict):
            raise ValueError(
                "Web SDK provenance.comments is required when comments are present"
            )
        if not str(comment_provenance.get("method") or "").strip():
            raise ValueError("Web SDK provenance.comments.method is required")
        if comment_provenance.get("scope") != WEBSDK_COMMENT_SCOPE:
            raise ValueError(
                f"Web SDK provenance.comments.scope must be {WEBSDK_COMMENT_SCOPE}"
            )
        for field in ("raw_count", "serialized_count"):
            completeness_count = comment_completeness.get(field)
            provenance_count = comment_provenance.get(field)
            if (
                isinstance(completeness_count, bool)
                or not isinstance(completeness_count, int)
                or completeness_count != len(comments)
            ):
                raise ValueError(
                    f"Web SDK completeness.comments.{field} must match comments length"
                )
            if (
                isinstance(provenance_count, bool)
                or not isinstance(provenance_count, int)
                or provenance_count != len(comments)
            ):
                raise ValueError(
                    f"Web SDK provenance.comments.{field} must match comments length"
                )
        if comment_completeness.get("serialization_errors") != []:
            raise ValueError(
                "Web SDK completeness.comments.serialization_errors must be an empty list"
            )

    board_id = source_board_id(payload)
    if not board_id:
        raise ValueError("Web SDK export is missing board.id")
    if expected_board_id and board_id != expected_board_id:
        raise ValueError(
            f"Web SDK board mismatch: expected {expected_board_id}, got {board_id}"
        )

    exported_at = parse_exported_at(payload.get("exported_at"))
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if exported_at > current + timedelta(minutes=5):
        raise ValueError("Web SDK exported_at is in the future")
    if max_age_hours >= 0 and current - exported_at > timedelta(hours=max_age_hours):
        raise ValueError(
            f"Web SDK export is stale (older than {max_age_hours:g} hours)"
        )
    return {
        "board_id": board_id,
        "exported_at": exported_at,
        "item_count": len(items),
        "comment_count": len(comments),
    }


def validate_rest_export(
    payload: Any,
    *,
    expected_board_id: str | None = None,
    max_age_hours: float = DEFAULT_MAX_SOURCE_AGE_HOURS,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("REST export must be a JSON object")
    max_age_hours = _finite_limit(max_age_hours, label="max_age_hours")
    if payload.get("source_surface") != "rest":
        raise ValueError("REST export source_surface must be 'rest'")
    if payload.get("export_scope") != "board":
        raise ValueError("REST export_scope must be 'board'")
    if payload.get("schema_version") != 1:
        raise ValueError(
            f"Unsupported REST schema_version: {payload.get('schema_version')!r}"
        )
    if not str(payload.get("exporter_version") or "").strip():
        raise ValueError("REST export is missing exporter_version")

    items = _validate_item_list(payload, source_label="REST")
    comments = _validate_comment_list(payload, source_label="REST")
    completeness = payload.get("completeness")
    if not isinstance(completeness, dict) or completeness.get("complete") is not True:
        raise ValueError("REST export completeness.complete must be true")
    for part in ("items", "comments", "assets"):
        part_status = completeness.get(part)
        if not isinstance(part_status, dict) or part_status.get("complete") is not True:
            raise ValueError(f"REST export completeness.{part}.complete must be true")
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict):
        raise ValueError("REST export is missing provenance")
    for part in ("items", "comments"):
        part_provenance = provenance.get(part)
        if (
            not isinstance(part_provenance, dict)
            or part_provenance.get("complete") is not True
        ):
            raise ValueError(f"REST provenance.{part}.complete must be true")
    comment_provenance = provenance["comments"]
    raw_comment_count = comment_provenance.get("raw_count")
    comment_count = comment_provenance.get("comment_count")
    if isinstance(raw_comment_count, bool) or not isinstance(raw_comment_count, int):
        raise ValueError("REST provenance.comments.raw_count must be an integer")
    if isinstance(comment_count, bool) or not isinstance(comment_count, int):
        raise ValueError("REST provenance.comments.comment_count must be an integer")
    if comment_count != len(comments) or raw_comment_count < comment_count:
        raise ValueError("REST provenance comment counts do not match comments")
    asset_provenance = provenance.get("assets")
    if (
        not isinstance(asset_provenance, dict)
        or not str(asset_provenance.get("strategy") or "").strip()
    ):
        raise ValueError("REST provenance.assets.strategy is required")
    validate_rest_payload_integrity(payload, require_complete=True)

    board_id = source_board_id(payload)
    if not board_id:
        raise ValueError("REST export is missing board.id")
    if expected_board_id and board_id != expected_board_id:
        raise ValueError(
            f"REST board mismatch: expected {expected_board_id}, got {board_id}"
        )
    provenance_board_id = str(provenance.get("board_id") or "").strip()
    if not provenance_board_id:
        raise ValueError("REST provenance.board_id is required")
    if provenance_board_id != board_id:
        raise ValueError(
            f"REST provenance board mismatch: {provenance_board_id} != {board_id}"
        )

    exported_at = parse_exported_at(payload.get("exported_at"), source_label="REST")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if exported_at > current + timedelta(minutes=5):
        raise ValueError("REST exported_at is in the future")
    if max_age_hours >= 0 and current - exported_at > timedelta(hours=max_age_hours):
        raise ValueError(f"REST export is stale (older than {max_age_hours:g} hours)")
    return {
        "board_id": board_id,
        "exported_at": exported_at,
        "item_count": len(items),
        "comment_count": len(comments),
    }


def _validate_selected_values(
    record: dict[str, Any], originals: dict[str, dict[str, Any]],
    normalized: dict[str, dict[str, Any]], *, label: str,
) -> None:
    """Replay REST priority, including nested fields and complete reply lists."""
    sdk = normalized.get("web_sdk", originals.get("web_sdk", {}))
    expected = deepcopy(originals.get("rest", sdk))
    if "rest" in originals and sdk:
        _deep_enrich(expected, sdk)
    # The canonical wrapper replaces these two endpoint-level annotations.
    # A download can add a local name, variant or normalized URL after merge.
    for key in ("source_surfaces", "source_provenance"):
        expected.pop(key, None)

    def check_fields(fields: dict, actual: dict) -> None:
        for key, value in fields.items():
            candidate = actual.get(key)
            if isinstance(value, dict) and isinstance(candidate, dict):
                check_fields(value, candidate)
            elif key not in actual or type(candidate) is not type(value) or candidate != value:
                raise ValueError(f"{label} value disagrees with source provenance: {key}")

    check_fields(expected, record)


def validate_canonical_export(
    payload: Any,
    *,
    expected_board_id: str | None = None,
    max_age_hours: float = DEFAULT_MAX_SOURCE_AGE_HOURS,
    max_source_skew_minutes: float = DEFAULT_MAX_SOURCE_SKEW_MINUTES,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Canonical export must be a JSON object")
    max_age_hours = _finite_limit(max_age_hours, label="max_age_hours")
    max_source_skew_minutes = _finite_limit(
        max_source_skew_minutes,
        label="max_source_skew_minutes",
    )
    expected_header = {
        "schema_version": CANONICAL_SCHEMA_VERSION,
        "source_surface": "canonical",
        "export_scope": "board",
        "exporter_version": CANONICAL_EXPORTER_VERSION,
    }
    for field, expected in expected_header.items():
        if payload.get(field) != expected:
            raise ValueError(f"Canonical {field} must be {expected!r}")

    items = _validate_item_list(payload, source_label="Canonical")
    comments = _validate_comment_list(payload, source_label="Canonical")
    completeness = payload.get("completeness")
    assets = completeness.get("assets") if isinstance(completeness, dict) else None
    has_inventory = isinstance(assets, dict) and "files" in assets
    source_records: dict[str, dict[str, list[dict[str, Any]]]] = {
        "rest": {"items": [], "comments": []},
        "web_sdk": {"items": [], "comments": []},
    }
    for label, records, collection in (
        ("item", items, "items"),
        ("comment", comments, "comments"),
    ):
        for index, record in enumerate(records):
            surfaces = record.get("source_surfaces")
            provenance = record.get("source_provenance")
            if (
                not isinstance(surfaces, list)
                or not surfaces
                or any(
                    not isinstance(surface, str) or surface not in source_records
                    for surface in surfaces
                )
                or len(surfaces) != len(set(surfaces))
            ):
                raise ValueError(
                    f"Canonical {label} #{index} has invalid source_surfaces"
                )
            if not isinstance(provenance, dict) or not isinstance(
                provenance.get("original_items"), dict
            ):
                raise ValueError(
                    f"Canonical {label} #{index} is missing original source provenance"
                )
            originals = provenance["original_items"]
            if (set(originals) != set(surfaces) or provenance.get("surfaces") != surfaces
                    or surfaces != [s for s in source_records if s in surfaces]):
                raise ValueError(
                    f"Canonical {label} #{index} source provenance does not match surfaces"
                )
            ordered_originals: dict[str, dict[str, Any]] = {}
            for surface in surfaces:
                original = originals.get(surface)
                if not isinstance(original, dict):
                    raise ValueError(
                        f"Canonical {label} #{index} original {surface} record is invalid"
                    )
                if str(original.get("id") or "") != str(record.get("id") or ""):
                    raise ValueError(
                        f"Canonical {label} #{index} original {surface} id mismatch"
                    )
                ordered_originals[surface] = original
                source_records[surface][collection].append(deepcopy(original))

            normalized = {}
            if label == "item" and "web_sdk" in ordered_originals:
                normalized["web_sdk"] = normalize_websdk_item(
                    ordered_originals["web_sdk"]
                )
            expected_provenance = _item_provenance(
                ordered_originals, normalized, selected_record=record if has_inventory else None
            )
            if provenance.get("field_sources") != expected_provenance["field_sources"]:
                raise ValueError(
                    f"Canonical {label} #{index} field provenance is inconsistent"
                )
            selected_fields = provenance.get("selected_field_sources")
            if (
                (selected_fields is not None or has_inventory)
                and selected_fields != expected_provenance["selected_field_sources"]
            ):
                raise ValueError(
                    f"Canonical {label} #{index} selected field provenance is inconsistent"
                )
            _validate_selected_values(
                record, ordered_originals, normalized, label=f"Canonical {label} #{index}"
            )
    if not isinstance(completeness, dict) or completeness.get("complete") is not True:
        raise ValueError("Canonical completeness.complete must be true")
    if completeness.get("capture_complete") is not True:
        raise ValueError("Canonical completeness.capture_complete must be true")
    if completeness.get("board_complete") is not False:
        raise ValueError("Canonical completeness.board_complete must be false")
    if completeness.get("coverage_basis") != CANONICAL_COVERAGE_BASIS:
        raise ValueError(
            f"Canonical completeness.coverage_basis must be {CANONICAL_COVERAGE_BASIS}"
        )
    if completeness.get("known_limitations") != list(CANONICAL_KNOWN_LIMITATIONS):
        raise ValueError("Canonical completeness.known_limitations is unsupported")
    for part in ("rest", "web_sdk", "comments", "assets"):
        status = completeness.get(part)
        if not isinstance(status, dict) or status.get("complete") is not True:
            raise ValueError(f"Canonical completeness.{part}.complete must be true")
    assets = completeness["assets"]
    if assets.get("checked") is not True or assets.get("missing") != []:
        raise ValueError("Canonical assets must be checked with no missing files")
    optional_missing = assets.get("optional_missing")
    requirements = assets.get("requirements")
    if not isinstance(optional_missing, list) or not isinstance(requirements, dict):
        raise ValueError("Canonical asset completeness metadata is malformed")
    requirement_counts = {
        key: _nonnegative_int(
            requirements.get(key), label=f"Canonical asset requirements.{key}"
        )
        for key in (
            "images",
            "documents",
            "doc_formats",
            "embeds",
            "failed",
            "optional_failed",
        )
    }
    if requirement_counts["failed"] != 0:
        raise ValueError("Canonical required asset failure count must be zero")
    if requirement_counts["optional_failed"] != len(optional_missing):
        raise ValueError("Canonical optional asset failure count is inconsistent")
    validate_asset_counts(items, requirements)

    board_id = source_board_id(payload)
    if not board_id:
        raise ValueError("Canonical export is missing board.id")
    if expected_board_id and board_id != expected_board_id:
        raise ValueError(
            f"Canonical board mismatch: expected {expected_board_id}, got {board_id}"
        )
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("board_id") != board_id:
        raise ValueError("Canonical provenance.board_id must match board.id")
    if not str(provenance.get("merge_strategy") or "").strip():
        raise ValueError("Canonical provenance.merge_strategy is required")
    counts = provenance.get("counts")
    if not isinstance(counts, dict):
        raise ValueError("Canonical provenance.counts is required")
    source_counts = {
        "rest_items": _nonnegative_int(
            completeness["rest"].get("items"),
            label="Canonical completeness.rest.items",
        ),
        "web_sdk_items": _nonnegative_int(
            completeness["web_sdk"].get("items"),
            label="Canonical completeness.web_sdk.items",
        ),
        "rest_comments": _nonnegative_int(
            completeness["rest"].get("comments"),
            label="Canonical completeness.rest.comments",
        ),
        "web_sdk_comments": _nonnegative_int(
            completeness["web_sdk"].get("comments"),
            label="Canonical completeness.web_sdk.comments",
        ),
    }
    comment_union_count = _nonnegative_int(
        completeness["comments"].get("items"),
        label="Canonical completeness.comments.items",
    )
    expected_counts = {
        "items": len(items),
        "comments": len(comments),
        **source_counts,
    }
    for field, value in counts.items():
        _nonnegative_int(value, label=f"Canonical provenance.counts.{field}")
    if counts != expected_counts:
        raise ValueError(
            "Canonical provenance counts do not match source and union records"
        )
    for surface, collections in source_records.items():
        for collection, entries in collections.items():
            if source_counts[f"{surface}_{collection}"] != len(entries):
                raise ValueError(f"Canonical {surface} {collection} count disagrees with original records")
    if comment_union_count != len(comments):
        raise ValueError("Canonical comment completeness count does not match comments")
    asset_provenance = provenance.get("assets")
    if (
        not isinstance(asset_provenance, dict)
        or not str(asset_provenance.get("strategy") or "").strip()
    ):
        raise ValueError("Canonical provenance.assets.strategy is required")

    source_metadata = payload.get("source_metadata")
    source_dates = provenance.get("source_exported_at")
    if not isinstance(source_metadata, dict) or not isinstance(source_dates, dict):
        raise ValueError("Canonical source metadata and timestamps are required")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    parsed_source_dates: list[datetime] = []
    for surface in ("rest", "web_sdk"):
        metadata = source_metadata.get(surface)
        if not isinstance(metadata, dict) or metadata.get("source_surface") != surface:
            raise ValueError(f"Canonical source_metadata.{surface} is invalid")
        if source_board_id(metadata) != board_id:
            raise ValueError(f"Canonical source_metadata.{surface} board mismatch")
        parsed = parse_exported_at(source_dates.get(surface), source_label=surface)
        metadata_date = parse_exported_at(
            metadata.get("exported_at"), source_label=f"{surface} metadata"
        )
        if parsed != metadata_date:
            raise ValueError(f"Canonical {surface} source timestamp mismatch")
        if parsed > current + timedelta(minutes=5):
            raise ValueError(f"Canonical {surface} source timestamp is in the future")
        if max_age_hours >= 0 and current - parsed > timedelta(hours=max_age_hours):
            raise ValueError(
                f"Canonical {surface} source is stale (older than {max_age_hours:g} hours)"
            )
        parsed_source_dates.append(parsed)


    reconstructed_rest = {
        **deepcopy(source_metadata["rest"]),
        "items": source_records["rest"]["items"],
        "comments": source_records["rest"]["comments"],
    }
    reconstructed_web = {
        **deepcopy(source_metadata["web_sdk"]),
        "items": source_records["web_sdk"]["items"],
    }
    web_provenance = reconstructed_web.get("provenance")
    if isinstance(web_provenance, dict) and "comments" in web_provenance:
        reconstructed_web["comments"] = source_records["web_sdk"]["comments"]
    validate_rest_export(
        reconstructed_rest,
        expected_board_id=board_id,
        max_age_hours=max_age_hours,
        now=current,
    )
    original_coverage = reconstructed_rest["completeness"]["comments"].get("thread_coverage")
    if completeness["comments"].get("thread_coverage") != original_coverage:
        raise ValueError("Canonical comment thread coverage disagrees with REST evidence")
    rest_assets = reconstructed_rest["completeness"]["assets"]
    if "files" in rest_assets:
        rest_files = rest_assets["files"]
        merged_files = assets.get("files")
        if not isinstance(rest_files, dict) or not isinstance(merged_files, dict) or any(
            name not in merged_files or merged_files[name] != info for name, info in rest_files.items()
        ):
            raise ValueError("Canonical asset checksums disagree with REST evidence")
    validate_websdk_export(
        reconstructed_web,
        expected_board_id=board_id,
        max_age_hours=max_age_hours,
        now=current,
    )

    if any("miro_mcp" in node for node in (source_metadata, provenance, source_dates, completeness)):
        from miro2obsidian.miro_mcp import linkage, validate_capture

        mcp = source_metadata.get("miro_mcp")
        captured_at = validate_capture(mcp, board_id)
        if (provenance.get("miro_mcp") != linkage(mcp, payload)
                or source_dates.get("miro_mcp") != mcp["exported_at"]
                or completeness.get("miro_mcp") != mcp["coverage"]):
            raise ValueError("Miro MCP provenance or coverage mismatch.")
        inventory = assets.get("files", {})
        if not isinstance(inventory, dict) or any(
            inventory.get(name) != expected for name, expected in mcp["files"].items()
        ):
            raise ValueError("Miro MCP files disagree with the canonical inventory.")
        if captured_at > current + timedelta(minutes=5) or (
            max_age_hours >= 0 and current - captured_at > timedelta(hours=max_age_hours)
        ):
            raise ValueError("Miro MCP capture is stale or in the future.")
        parsed_source_dates.append(captured_at)

    declared_skew = provenance.get("source_skew_seconds")
    actual_skew = (max(parsed_source_dates) - min(parsed_source_dates)).total_seconds()
    if (
        isinstance(declared_skew, bool)
        or not isinstance(declared_skew, (int, float))
        or not math.isfinite(float(declared_skew))
        or float(declared_skew) < 0
    ):
        raise ValueError(
            "Canonical provenance.source_skew_seconds must be a finite nonnegative number"
        )
    if abs(float(declared_skew) - actual_skew) > 0.001:
        raise ValueError(
            "Canonical source skew metadata does not match source timestamps"
        )
    if max_source_skew_minutes >= 0 and actual_skew > max_source_skew_minutes * 60:
        raise ValueError(
            f"Canonical source timestamps differ by more than {max_source_skew_minutes:g} minutes"
        )

    exported_at = parse_exported_at(
        payload.get("exported_at"), source_label="Canonical"
    )
    if exported_at != max(parsed_source_dates):
        raise ValueError("Canonical exported_at must equal the newest source timestamp")
    merged_at = parse_exported_at(
        payload.get("merged_at"), source_label="Canonical merged_at"
    )
    if merged_at < exported_at:
        raise ValueError("Canonical merged_at cannot precede its newest source")
    if merged_at > current + timedelta(minutes=5):
        raise ValueError("Canonical merged_at is in the future")
    return {
        "board_id": board_id,
        "exported_at": exported_at,
        "item_count": len(items),
        "comment_count": len(comments),
    }


def _root_items(root: Any) -> list[dict[str, Any]]:
    value = root.get("items", []) if isinstance(root, dict) else root
    if isinstance(value, list):
        return [deepcopy(item) for item in value if isinstance(item, dict)]
    return [deepcopy(item) for item in iter_items(value)]


def _root_comments(root: Any) -> list[dict[str, Any]]:
    if not isinstance(root, dict) or not isinstance(root.get("comments"), list):
        return []
    return [deepcopy(item) for item in root["comments"] if isinstance(item, dict)]


def _root_metadata(root: Any) -> dict[str, Any]:
    if not isinstance(root, dict):
        return {}
    return {
        key: deepcopy(value)
        for key, value in root.items()
        if key not in {"items", "comments"}
    }


def _deep_enrich(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, source_value in source.items():
        if key not in target or target[key] in _EMPTY_VALUES:
            target[key] = deepcopy(source_value)
        elif isinstance(target[key], dict) and isinstance(source_value, dict):
            _deep_enrich(target[key], source_value)


def _leaf_paths(value: Any, prefix: tuple[str, ...] = ()) -> Iterable[str]:
    if isinstance(value, dict):
        for key, nested in value.items():
            yield from _leaf_paths(nested, (*prefix, str(key)))
    elif isinstance(value, list):
        if value:
            yield ".".join(prefix)
    elif value not in (None, ""):
        yield ".".join(prefix)


def _item_provenance(
    source_items: dict[str, dict[str, Any]], normalized: dict[str, dict[str, Any]],
    *, selected_record: dict[str, Any] | None,
) -> dict[str, Any]:
    field_sources: dict[str, list[str]] = {}
    for surface, item in {**source_items, **normalized}.items():
        for path in _leaf_paths(item):
            field_sources.setdefault(path, [])
            if surface not in field_sources[path]:
                field_sources[path].append(surface)
    # Earlier exports recorded the first available source for every path,
    # even if a scalar on REST blocked a nested SDK field. Only actual merged
    # leaves have a selected value. The wrapper annotations are generated.
    selected_paths = field_sources.keys()
    if selected_record is not None:
        selected_paths = selected_paths & set(_leaf_paths({
            k: v for k, v in selected_record.items() if k not in {"source_provenance", "source_surfaces"}
        }))
    return {
        "surfaces": list(source_items),
        "field_sources": dict(sorted(field_sources.items())),
        "selected_field_sources": {path: field_sources[path][0] for path in sorted(selected_paths)},
        "original_items": deepcopy(source_items),
    }


def _with_provenance(
    canonical: dict[str, Any],
    source_items: dict[str, dict[str, Any]],
    *,
    normalized: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    canonical["source_surfaces"] = list(source_items)
    canonical["source_provenance"] = _item_provenance(
        source_items, normalized or {}, selected_record=canonical
    )
    return canonical


def _items_by_id(
    items: Iterable[dict[str, Any]],
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    order: list[str] = []
    indexed: dict[str, dict[str, Any]] = {}
    for item in items:
        item_id = str(item.get("id") or "").strip()
        if not item_id:
            raise ValueError("Source item is missing id")
        if item_id not in indexed:
            order.append(item_id)
            indexed[item_id] = deepcopy(item)
        else:
            _deep_enrich(indexed[item_id], item)
    return order, indexed


def _merge_comments(rest_root: Any, websdk_root: Any) -> list[dict[str, Any]]:
    rest_order, rest_by_id = _items_by_id(_root_comments(rest_root))
    web_order, web_by_id = _items_by_id(_root_comments(websdk_root))
    merged: list[dict[str, Any]] = []
    for comment_id in [
        *rest_order,
        *(candidate for candidate in web_order if candidate not in rest_by_id),
    ]:
        rest_comment = rest_by_id.get(comment_id)
        web_comment = web_by_id.get(comment_id)
        canonical = deepcopy(rest_comment or web_comment or {})
        if rest_comment and web_comment:
            _deep_enrich(canonical, web_comment)
        sources = {
            key: value
            for key, value in (("rest", rest_comment), ("web_sdk", web_comment))
            if value is not None
        }
        merged.append(_with_provenance(canonical, sources))
    return merged


def merge_sources(
    rest_root: Any,
    websdk_root: Any,
    *,
    board_id: str | None = None,
    max_age_hours: float = DEFAULT_MAX_SOURCE_AGE_HOURS,
    max_source_skew_minutes: float = DEFAULT_MAX_SOURCE_SKEW_MINUTES,
    now: datetime | None = None,
) -> dict[str, Any]:
    expected_board_id = (
        board_id or source_board_id(rest_root) or source_board_id(websdk_root)
    )
    max_age_hours = _finite_limit(max_age_hours, label="max_age_hours")
    max_source_skew_minutes = _finite_limit(
        max_source_skew_minutes,
        label="max_source_skew_minutes",
    )
    rest_info = validate_rest_export(
        rest_root,
        expected_board_id=expected_board_id,
        max_age_hours=max_age_hours,
        now=now,
    )
    websdk_info = validate_websdk_export(
        websdk_root,
        expected_board_id=expected_board_id,
        max_age_hours=max_age_hours,
        now=now,
    )
    source_skew = abs(rest_info["exported_at"] - websdk_info["exported_at"])
    if max_source_skew_minutes >= 0 and source_skew > timedelta(
        minutes=max_source_skew_minutes
    ):
        raise ValueError(
            f"REST/Web SDK export timestamps differ by more than {max_source_skew_minutes:g} minutes"
        )

    rest_order, rest_by_id = _items_by_id(_root_items(rest_root))
    web_order, web_by_id = _items_by_id(_root_items(websdk_root))
    merged_items: list[dict[str, Any]] = []
    for item_id in [
        *rest_order,
        *(candidate for candidate in web_order if candidate not in rest_by_id),
    ]:
        rest_item = rest_by_id.get(item_id)
        web_item = web_by_id.get(item_id)
        normalized_web = normalize_websdk_item(web_item) if web_item else None
        canonical = deepcopy(rest_item or normalized_web or {})
        if rest_item and normalized_web:
            _deep_enrich(canonical, normalized_web)
        sources = {
            key: value
            for key, value in (("rest", rest_item), ("web_sdk", web_item))
            if value is not None
        }
        normalized = {"web_sdk": normalized_web} if normalized_web else {}
        merged_items.append(_with_provenance(canonical, sources, normalized=normalized))

    rest_board = (
        rest_root.get("board")
        if isinstance(rest_root, dict) and isinstance(rest_root.get("board"), dict)
        else {}
    )
    board = deepcopy(rest_board)
    _deep_enrich(board, websdk_root.get("board") or {})
    board.setdefault("id", websdk_info["board_id"])
    merged_comments = _merge_comments(rest_root, websdk_root)
    latest_export = max(rest_info["exported_at"], websdk_info["exported_at"])
    merge_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if merge_time < latest_export:
        merge_time = latest_export

    return {
        "schema_version": CANONICAL_SCHEMA_VERSION,
        "source_surface": "canonical",
        "export_scope": "board",
        "exporter_version": CANONICAL_EXPORTER_VERSION,
        "exported_at": latest_export.isoformat(),
        "merged_at": merge_time.isoformat(),
        "board": board,
        "items": merged_items,
        "comments": merged_comments,
        "source_metadata": {
            "rest": _root_metadata(rest_root),
            "web_sdk": _root_metadata(websdk_root),
        },
        "provenance": {
            "merge_strategy": "rest_canonical_with_web_sdk_missing_field_enrichment",
            "board_id": rest_info["board_id"],
            "source_exported_at": {
                "rest": rest_info["exported_at"].isoformat(),
                "web_sdk": websdk_info["exported_at"].isoformat(),
            },
            "source_skew_seconds": source_skew.total_seconds(),
            "counts": {
                "items": len(merged_items),
                "comments": len(merged_comments),
                "rest_items": rest_info["item_count"],
                "web_sdk_items": websdk_info["item_count"],
                "rest_comments": rest_info["comment_count"],
                "web_sdk_comments": websdk_info["comment_count"],
            },
        },
        "completeness": {
            "complete": False,
            "capture_complete": False,
            "board_complete": False,
            "coverage_basis": CANONICAL_COVERAGE_BASIS,
            "known_limitations": list(CANONICAL_KNOWN_LIMITATIONS),
            "rest": {
                "complete": True,
                "items": rest_info["item_count"],
                "comments": rest_info["comment_count"],
            },
            "web_sdk": {
                "complete": True,
                "items": websdk_info["item_count"],
                "comments": websdk_info["comment_count"],
            },
            "comments": {
                "complete": True, "items": len(merged_comments),
                **({
                    "scope": "available_collection_pages",
                    "thread_coverage": deepcopy(rest_root["completeness"]["comments"]["thread_coverage"]),
                } if "thread_coverage" in rest_root["completeness"]["comments"] else {}),
            },
            "assets": {"complete": False, "checked": False},
        },
    }


def add_mcp_evidence(merged: dict[str, Any], capture: dict[str, Any]) -> None:
    """Attach independent board reads to an unpublished union, preserving item selection."""
    from miro2obsidian.miro_mcp import linkage, validate_capture

    validate_capture(capture, source_board_id(merged))
    sources = merged["provenance"]["source_exported_at"]
    sources["miro_mcp"] = capture["exported_at"]
    dates = [parse_exported_at(value, source_label=key) for key, value in sources.items()]
    merged["source_metadata"]["miro_mcp"] = capture
    merged["provenance"]["miro_mcp"] = linkage(capture, merged)
    merged["completeness"]["miro_mcp"] = deepcopy(capture["coverage"])
    merged["provenance"]["source_skew_seconds"] = (max(dates) - min(dates)).total_seconds()
    merged["exported_at"] = max(dates).isoformat()
    merged["merged_at"] = max(datetime.now(timezone.utc), max(dates)).isoformat()


def finalize_merged_export(
    merged: dict[str, Any],
    *,
    source_json: Path,
    output_json: Path,
    token: str | None = None,
    max_age_hours: float = DEFAULT_MAX_SOURCE_AGE_HOURS,
    max_source_skew_minutes: float = DEFAULT_MAX_SOURCE_SKEW_MINUTES,
) -> dict[str, Any]:
    payload = deepcopy(merged)
    originals = image_originals(payload.get("source_metadata", {}).get("web_sdk", {}))
    if token is None:
        source_missing = validate_export_assets(
            [item for item in payload["items"] if not (
                item.get("type") == "image" and str(item.get("id")) in originals and not item.get("local_name")
            )], output_path=source_json
        )
        if source_missing:
            raise RuntimeError(
                "Source sidecar does not satisfy merged assets: "
                + "; ".join(source_missing[:5])
            )

    with staged_export_path(output_json) as staged_json:
        rest_metadata = payload.get("source_metadata", {}).get("rest", {})
        sidecar_records = [
            *payload["items"],
            *stable_enrichment_items(rest_metadata),
        ]
        copy_referenced_sidecar(
            sidecar_records,
            source_json=source_json,
            staged_json=staged_json,
        )
        if originals:
            save_originals(payload["items"], originals, staged_json)
        asset_stats = None
        if token is not None:
            asset_stats = download_export_assets(
                payload["items"],
                output_path=staged_json,
                token=token,
                strict=False,
            )
        if "miro_mcp" in payload["source_metadata"]:
            from miro2obsidian.miro_mcp import materialize, validate_capture

            mcp = payload["source_metadata"]["miro_mcp"]
            validate_capture(mcp, source_board_id(payload))
            sidecar_records.extend(materialize(mcp, staged_json))
        output_missing = validate_export_assets(
            payload["items"], output_path=staged_json
        )
        optional_missing = validate_optional_export_assets(
            payload["items"], output_path=staged_json
        )
        if output_missing:
            raise RuntimeError(
                "Staged canonical sidecar is incomplete: "
                + "; ".join(output_missing[:5])
            )
        payload["provenance"]["assets"] = {
            "strategy": (
                "referenced_rest_assets_plus_merged_downloads"
                if token is not None
                else "referenced_rest_assets_only"
            ),
            "source": "source_metadata.rest",
            **({"web_sdk_originals": sorted(originals)} if originals else {}),
        }
        requirements = asset_stats or {
            **summarize_export_asset_requirements(payload["items"]),
            "failed": 0,
            "optional_failed": len(optional_missing),
        }
        payload["completeness"]["assets"] = {
            "complete": True,
            "checked": True,
            "missing": [],
            "optional_missing": optional_missing,
            "requirements": {**requirements, "image_previews": image_preview_count(payload["items"])},
            "files": asset_inventory(sidecar_records, staged_json),
        }
        payload["completeness"]["capture_complete"] = True
        payload["completeness"]["complete"] = True
        validate_canonical_export(
            payload,
            expected_board_id=source_board_id(payload),
            max_age_hours=max_age_hours,
            max_source_skew_minutes=max_source_skew_minutes,
        )
        write_json(staged_json, payload)
        publish_staged_bundle(staged_json, output_json)
    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Merge REST and Web SDK Miro exports into one converter-ready source JSON."
    )
    parser.add_argument("--rest-json", type=Path, required=True)
    parser.add_argument("--websdk-json", type=Path, required=True)
    parser.add_argument("--board-id", required=True)
    parser.add_argument(
        "--max-age-hours", type=float, default=DEFAULT_MAX_SOURCE_AGE_HOURS
    )
    parser.add_argument(
        "--max-source-skew-minutes",
        type=float,
        default=DEFAULT_MAX_SOURCE_SKEW_MINUTES,
    )
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    protect_input_file(args.websdk_json, args.output, label="Web SDK capture")
    protect_input_file(args.rest_json, args.output, label="REST export")
    merged = merge_sources(
        load_json(args.rest_json),
        load_json(args.websdk_json),
        board_id=args.board_id,
        max_age_hours=args.max_age_hours,
        max_source_skew_minutes=args.max_source_skew_minutes,
    )
    merged = finalize_merged_export(
        merged,
        source_json=args.rest_json,
        output_json=args.output,
        max_age_hours=args.max_age_hours,
        max_source_skew_minutes=args.max_source_skew_minutes,
    )
    print(f"merged_items={len(merged['items'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
