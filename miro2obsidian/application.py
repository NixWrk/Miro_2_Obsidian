from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from Json_2_Canvas.attachment_store import share_board_attachments
from Json_2_Canvas.Converter import (
    _attachment_destination,
    convert_miro_to_canvas,
    source_completeness_issues,
)
from Json_2_Canvas.output_formats import (
    ADVANCED_CANVAS,
    RAW_JSON,
    apply_output_format,
    normalize_output_format,
)
from Json_2_Canvas.publication import write_json_atomic
from Json_2_Canvas.Scale_engine import OBSIDIAN_FONT_SIZE, ViewProfile, compute_scale_preview
from miro2obsidian.schema import validate_board
from scripts.miro_export_bundle import protect_input_file, sidecar_path, staged_export_path
from scripts.merge_miro_sources import (
    add_mcp_evidence,
    finalize_merged_export,
    merge_sources,
    validate_canonical_export,
    validate_rest_export,
    validate_websdk_export,
)
from scripts.miro_capability_probe import load_json
from scripts.sdk_originals import image_originals
from scripts.miro_rest_export_board import export_complete_board_source, verify_export_files
from scripts.obsidian_plugin_setup import (
    ADVANCED_CANVAS_VERSION,
    setup_obsidian_plugins,
)


@dataclass(frozen=True)
class PipelineResult:
    source_json: Path
    canvas_path: Path
    item_count: int
    asset_stats: dict[str, int]
    scale: float
    scale_context: dict[str, Any]
    messages: list[str]
    completeness: dict[str, Any] = field(default_factory=dict)
    #: What `canvas_path` actually is: a written Canvas board ("canvas") or,
    #: for `--format raw-json`, the canonical Miro export JSON ("raw_json").
    #: Kept separate from the path itself so a raw-json result never pretends
    #: a Canvas was written.
    output_kind: str = "canvas"
    #: Counts from folding this board's attachments into the shared store
    #: (empty when `share_attachments=False` or the output is raw-json).
    attachment_share_stats: dict[str, int] = field(default_factory=dict)
    source_surface: str = ""
    comment_count: int = 0
    read_limits: dict[str, int] = field(default_factory=dict)


def source_read_limits(payload: Any) -> dict[str, int]:
    """Distinguish unavailable optional API reads from local file integrity."""
    def obj(value):
        return value if isinstance(value, dict) else {}

    root = obj(payload)
    sources = obj(root.get("source_metadata"))
    rest = obj(sources.get("rest", root))
    sdk = obj(sources.get("web_sdk", root))
    for key in ("provenance", "items", "endpoint_export", "read_details", "public_reads"):
        rest = obj(rest.get(key))
    enrichment = obj(obj(sdk.get("provenance")).get("read_enrichment"))
    outcomes = enrichment.get("outcomes")
    limits = {
        "mcp_limitations": obj(obj(root.get("completeness")).get("miro_mcp")).get("limitations", 0),
        "rest_unavailable": len(rest["unavailable"]) if isinstance(rest.get("unavailable"), list) else 0,
        "accessibility_truncated": int(obj(rest.get("accessibility")).get("truncated") is True),
        "sdk_unavailable": sum(obj(entry).get("status") == "unavailable" for entry in outcomes)
        if isinstance(outcomes, list) else 0,
    }
    return {key: count for key, count in limits.items() if count}


def pipeline_result_is_degraded(result: PipelineResult) -> bool:
    return bool(result.completeness) and result.completeness.get("complete") is not True


def _validated_scale(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("scale must be a positive finite number")
    try:
        scale = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("scale must be a positive finite number") from exc
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("scale must be a positive finite number")
    return scale


def resolve_scale(
    source_json: Path,
    *,
    explicit_scale: float | None,
    profile: ViewProfile,
) -> tuple[float, dict[str, Any]]:
    if explicit_scale is not None:
        return _validated_scale(explicit_scale), {"scale_source": "explicit"}

    info = compute_scale_preview(str(source_json), profile, OBSIDIAN_FONT_SIZE)
    context = dict(info.get("context") or {})
    context["scale_source"] = "auto"
    return _validated_scale(info["scale"]), context


def _check_canvas(board: dict[str, Any], vault: Path, *, complete: bool) -> None:
    """Check generated geometry and references before replacing an older board."""
    issues = validate_board(board)
    if issues:
        raise ValueError(f"Canvas failed schema validation: {issues[0]}")
    nodes = board["nodes"]
    ids = {node["id"] for node in nodes}
    if len(ids) != len(nodes):
        raise ValueError("Canvas contains duplicate node IDs")
    for edge in board["edges"]:
        if edge["fromNode"] not in ids or edge["toNode"] not in ids:
            raise ValueError(f"Canvas edge has a missing endpoint: {edge['id']}")
    for node in nodes:
        if node["type"] == "file":
            asset = (vault / node["file"]).resolve()
            if not asset.is_relative_to(vault) or (complete and not asset.is_file()):
                raise ValueError(f"Canvas file is missing or outside the vault: {node['file']}")


def _convert_board(
    *, source_json: Path, target_dir: Path, vault_root: Path, scale: float,
    min_font_px: int, theme: str, text_style_mode: str, output_format: str,
    attachment_dir: Path | None, share_attachments: bool, complete: bool,
    log: Callable[[str], None],
) -> tuple[Path, dict[str, int]]:
    """Publish the requested format once, within the converter's rollback boundary."""
    stats: dict[str, int] = {}

    def publish(path: Path, board: dict[str, Any]) -> None:
        if output_format != ADVANCED_CANVAS:
            board = apply_output_format(board, output_format)
        _check_canvas(board, vault_root.resolve(), complete=complete)
        if not share_attachments:
            write_json_atomic(path, board)
            return
        sidecar = _attachment_destination(
            str(source_json), str(target_dir), str(attachment_dir) if attachment_dir else None,
        )
        log("Sharing identical attachments by content hash.")
        stats.update(share_board_attachments(
            path, vault_root, (attachment_dir or vault_root) / "Miro attachments",
            sidecar_dir=sidecar, board_to_publish=board,
            preserve_sidecar=sidecar.resolve() == sidecar_path(source_json).resolve(),
            logger=log,
        ))

    canvas_path = Path(convert_miro_to_canvas(
        str(source_json), str(target_dir), str(vault_root),
        scale=scale, min_font_px=min_font_px, theme=theme, text_style_mode=text_style_mode,
        attachment_dir=str(attachment_dir) if attachment_dir else None,
        publish_canvas=publish,
    ))
    log(f"Canvas written: {canvas_path}")
    return canvas_path, stats


def _install_obsidian_plugins_for_format(
    *,
    output_format: str,
    vault_root: Path,
    advanced_canvas_source_plugins_dir: Path | None,
    advanced_canvas_version: str,
    log: Callable[[str], None],
) -> None:
    """Advanced Canvas is only meaningful for the advanced-canvas format."""
    if output_format != ADVANCED_CANVAS:
        log(
            f"Skipping Advanced Canvas plugin install: output_format={output_format} "
            "does not use it."
        )
        return
    log("Installing/enabling Advanced Canvas and Canvas Zoom Unlock in the selected vault.")
    setup_obsidian_plugins(
        vault_root,
        advanced_source_plugins_dir=advanced_canvas_source_plugins_dir,
        advanced_version=advanced_canvas_version,
        logger=log,
    )


def board_id_from_reference(reference: str) -> str:
    """Accept an ID or a board link, discarding view parameters before any requests."""
    value = reference.strip()
    if "://" in value:
        url = urlsplit(value)
        match = re.fullmatch(r"/app/board/([^/]+)/?", url.path)
        if url.scheme != "https" or url.netloc.lower() != "miro.com" or not match:
            raise ValueError("Paste a link like https://miro.com/app/board/BOARD_ID/.")
        value = match.group(1)
    value = unquote(value)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}={0,2}", value):
        raise ValueError("Enter a Miro board ID or a complete Miro board link.")
    return value


def folder_source_path(folder: Path, board_id: str) -> Path:
    from miro2obsidian.websdk_server import board_dirname

    return folder / "_miro_sources" / f"board-{board_dirname(board_id)}.json"


def read_mcp_source(board_id, *, items=(), max_calls=40, interactive=True, logger=None, client=None):
    """Use only the official Miro MCP connection, never the REST app's credentials."""
    from miro2obsidian.miro_mcp import capture_mcp
    from miro2obsidian.miro_mcp_client import MiroMcpClient

    board_id = board_id_from_reference(board_id)
    if not 1 <= max_calls <= 1000:
        raise ValueError("Miro MCP call limit must be between 1 and 1000.")
    if client is not None:
        return capture_mcp(client, board_id, items=items, max_calls=max_calls, logger=logger)
    with MiroMcpClient(interactive=interactive, logger=logger) as session:
        return capture_mcp(session, board_id, items=items, max_calls=max_calls, logger=logger)


def verify_mcp_snapshot(payload, reference=None, *, source_json=None):
    from miro2obsidian.miro_mcp import validate_capture, verify_files

    if not isinstance(payload, dict) or not isinstance(payload.get("board_id"), str):
        raise ValueError("Missing MCP board ID.")
    validate_capture(payload, board_id_from_reference(reference or payload["board_id"]))
    if source_json is not None:
        verify_files(payload, source_json)


def export_mcp_snapshot(reference, folder, **options):
    """Save an independently verifiable MCP observation without REST or Web SDK."""
    from miro2obsidian.miro_mcp import materialize, validate_capture
    from scripts.miro_export_bundle import is_link_or_reparse, publish_staged_bundle

    board_id = board_id_from_reference(reference)
    destination = folder_source_path(Path(folder), board_id).with_suffix(".miro-mcp.json")
    if is_link_or_reparse(destination.parent) or is_link_or_reparse(destination):
        raise ValueError("Choose an export folder without links to other locations.")
    capture = read_mcp_source(board_id, **options)
    validate_capture(capture, board_id)
    with staged_export_path(destination) as staged:
        materialize(capture, staged)
        write_json_atomic(staged, capture)
        publish_staged_bundle(staged, destination)
    return destination, capture["coverage"]


def run_rest_experimental_pipeline(
    *,
    board_id: str,
    token: str,
    source_json: Path,
    target_dir: Path | None = None,
    vault_root: Path | None = None,
    scale: float | None = None,
    view_profile: ViewProfile | None = None,
    min_font_px: int = 8,
    theme: str = "dark",
    text_style_mode: str = "miro",
    allow_missing_assets: bool = False,
    prefer_experimental: bool = True,
    websdk_json: Path | None = None,
    websdk_auto: bool = False,
    websdk_timeout: float = 300,
    websdk_open_board: bool = True,
    miro_mcp: bool = False,
    mcp_call_limit: int = 40,
    mcp_interactive: bool = True,
    mcp_client=None,
    output_format: str = ADVANCED_CANVAS,
    install_obsidian_plugins: bool = False,
    advanced_canvas_source_plugins_dir: Path | None = None,
    advanced_canvas_version: str = ADVANCED_CANVAS_VERSION,
    attachment_dir: Path | None = None,
    share_attachments: bool = True,
    logger: Callable[[str], None] | None = None,
) -> PipelineResult:
    messages: list[str] = []

    def log(message: str) -> None:
        messages.append(message)
        if logger:
            logger(message)

    source_json = Path(source_json)
    output_format = normalize_output_format(output_format)
    if output_format != RAW_JSON and (target_dir is None or vault_root is None):
        raise ValueError("Canvas output requires target_dir and vault_root.")
    target_dir = Path(target_dir) if target_dir is not None else source_json.parent
    vault_root = Path(vault_root) if vault_root is not None else None
    attachment_dir = Path(attachment_dir) if attachment_dir else None
    profile = view_profile or ViewProfile(min_font_px=min_font_px)
    if scale is not None:
        _validated_scale(scale)
    if miro_mcp and not (websdk_auto or websdk_json is not None):
        raise ValueError("Miro MCP enrichment requires REST + Web SDK. Use mcp-export for MCP alone.")
    if miro_mcp and not 1 <= mcp_call_limit <= 1000:
        raise ValueError("Miro MCP call limit must be between 1 and 1000.")
    if websdk_auto and websdk_json is not None:
        raise ValueError("Choose automatic Web SDK capture or a file.")
    if (websdk_auto or websdk_json is not None) and allow_missing_assets:
        raise ValueError(
            "Web SDK union requires a complete REST asset source; "
            "--allow-missing-assets is diagnostic-only."
        )

    if websdk_auto:
        from miro2obsidian.websdk_capture import capture_board

        board_id = board_id_from_reference(board_id)
        if not 0 < websdk_timeout <= 1800:
            raise ValueError("Web SDK timeout must be greater than 0 and at most 1800 seconds.")
        websdk_json = capture_board(
            board_id, timeout_seconds=websdk_timeout, open_board=websdk_open_board, on_status=log,
        )
    if websdk_json is not None:
        websdk_json = Path(websdk_json)
        protect_input_file(websdk_json, source_json, label="Web SDK capture")
        log("Checking the Web SDK board, scope and capture time.")
        websdk = load_json(websdk_json)
        validate_websdk_export(websdk, expected_board_id=board_id)

    rest_label = "REST v2-experimental" if prefer_experimental else "REST v2 stable"
    log(f"Exporting the complete board through {rest_label}.")
    if websdk_json is None:
        payload, export_info = export_complete_board_source(
            board_id=board_id,
            token=token,
            output_path=source_json,
            prefer_experimental=prefer_experimental,
            download_assets=True,
            allow_missing_assets=allow_missing_assets,
            logger=log,
        )
    else:
        with staged_export_path(source_json) as staged_rest_json:
            payload, export_info = export_complete_board_source(
                board_id=board_id,
                token=token,
                output_path=staged_rest_json,
                **({"sdk_originals": image_originals(websdk)} if image_originals(websdk) else {}),
                prefer_experimental=prefer_experimental,
                download_assets=True,
                allow_missing_assets=False,
                logger=log,
            )
            log(f"Merging verified Web SDK export: {websdk_json}")
            merged = merge_sources(
                payload,
                websdk,
                board_id=board_id,
            )
            if miro_mcp:
                capture = read_mcp_source(
                    board_id, items=merged["items"], max_calls=mcp_call_limit,
                    interactive=mcp_interactive, logger=log, client=mcp_client,
                )
                add_mcp_evidence(merged, capture)
                log(f"Miro MCP reads saved: {capture['coverage']['successful_calls']}")
            payload = finalize_merged_export(
                merged,
                source_json=staged_rest_json,
                output_json=source_json,
                token=token,
            )
        if websdk_auto:
            verify_export_files(payload, source_json)
        log("Canonical REST + Web SDK union is complete.")

    if install_obsidian_plugins and output_format != RAW_JSON:
        _install_obsidian_plugins_for_format(
            output_format=output_format,
            vault_root=vault_root,
            advanced_canvas_source_plugins_dir=advanced_canvas_source_plugins_dir,
            advanced_canvas_version=advanced_canvas_version,
            log=log,
        )

    items = payload["items"]
    completeness = dict(payload["completeness"])
    asset_stats = dict(
        (completeness.get("assets") or {}).get("requirements")
        or export_info["asset_stats"]
    )
    if asset_stats.get("image_previews"):
        log(f"Image previews substituted for originals: {asset_stats['image_previews']}")
    if asset_stats.get("optional_failed"):
        log(f"Unavailable optional embed previews: {asset_stats['optional_failed']}")

    if output_format == RAW_JSON:
        log(
            "Format raw-json: stopping after export/merge; "
            f"the canonical Miro export at {source_json} is the deliverable."
        )
        return PipelineResult(
            source_json=source_json,
            canvas_path=source_json,
            item_count=len(items),
            asset_stats=asset_stats,
            scale=1.0,
            scale_context={"scale_source": "not_applicable"},
            messages=messages,
            completeness=completeness,
            output_kind="raw_json",
            source_surface=payload.get("source_surface", ""),
            comment_count=len(payload.get("comments", [])),
            read_limits=source_read_limits(payload),
        )

    selected_scale, scale_context = resolve_scale(
        source_json,
        explicit_scale=scale,
        profile=profile,
    )
    log(
        f"Converting through the single Converter.py path at scale={selected_scale:.6f}."
    )
    canvas_path, share_stats = _convert_board(
        source_json=source_json, target_dir=target_dir, vault_root=vault_root,
        scale=selected_scale, min_font_px=min_font_px, theme=theme,
        text_style_mode=text_style_mode, output_format=output_format,
        attachment_dir=attachment_dir, share_attachments=share_attachments,
        complete=completeness.get("complete") is True, log=log,
    )

    return PipelineResult(
        source_json=source_json,
        canvas_path=canvas_path,
        item_count=len(items),
        asset_stats=asset_stats,
        source_surface=payload.get("source_surface", ""),
        comment_count=len(payload.get("comments", [])),
        read_limits=source_read_limits(payload),
        scale=selected_scale,
        scale_context=scale_context,
        messages=messages,
        completeness=completeness,
        output_kind="canvas",
        attachment_share_stats=share_stats,
    )


def inspect_existing_source(source_json: Path) -> tuple[Any, dict[str, Any]]:
    try:
        payload = load_json(Path(source_json))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Existing JSON cannot be read: {exc}") from exc

    issues: list[str] = []
    surface = payload.get("source_surface") if isinstance(payload, dict) else None
    validator = {
        "rest": validate_rest_export,
        "canonical": validate_canonical_export,
    }.get(str(surface))
    if validator is None:
        issues.append("source is not a verified REST or canonical board envelope")
    else:
        try:
            validator(payload, max_age_hours=-1)
        except ValueError as exc:
            issues.append(str(exc))

    declared = payload.get("completeness") if isinstance(payload, dict) else None
    if not isinstance(declared, dict):
        issues.append("completeness envelope is missing")
        declared = {}
    else:
        issues.extend(source_completeness_issues(payload, include_coverage_limits=False))
        required_sections = {
            "rest": ("items", "comments", "assets"),
            "canonical": ("rest", "web_sdk", "comments", "assets"),
        }.get(str(surface), ())
        for section_name in required_sections:
            if section_name not in declared:
                issues.append(f"completeness.{section_name} is missing")
        assets = declared.get("assets")
        if isinstance(assets, dict) and assets.get("checked") is not True:
            issues.append("completeness.assets.checked is not true")

    if not issues:
        # A file that was present on export may have been lost or corrupted
        # during transfer. An explicit legacy import cannot waive this check.
        verify_export_files(payload, Path(source_json))
    issues = list(dict.fromkeys(issues))
    completeness = {
        **declared,
        "complete": not issues,
        "verified": not issues,
        "issues": issues,
    }
    return payload, completeness


def run_existing_json_pipeline(
    *,
    source_json: Path,
    target_dir: Path,
    vault_root: Path,
    scale: float | None = None,
    view_profile: ViewProfile | None = None,
    min_font_px: int = 8,
    theme: str = "dark",
    text_style_mode: str = "miro",
    allow_incomplete_source: bool = False,
    output_format: str = ADVANCED_CANVAS,
    install_obsidian_plugins: bool = False,
    advanced_canvas_source_plugins_dir: Path | None = None,
    advanced_canvas_version: str = ADVANCED_CANVAS_VERSION,
    attachment_dir: Path | None = None,
    share_attachments: bool = True,
    logger: Callable[[str], None] | None = None,
) -> PipelineResult:
    messages: list[str] = []

    def log(message: str) -> None:
        messages.append(message)
        if logger:
            logger(message)

    source_json = Path(source_json)
    target_dir = Path(target_dir)
    vault_root = Path(vault_root)
    attachment_dir = Path(attachment_dir) if attachment_dir else None
    profile = view_profile or ViewProfile(min_font_px=min_font_px)
    output_format = normalize_output_format(output_format)
    if output_format == RAW_JSON:
        raise ValueError(
            "output_format='raw-json' has no board to write on the existing-JSON "
            "pipeline: the input file is already the raw Miro export JSON."
        )
    if scale is not None:
        _validated_scale(scale)
    payload, completeness = inspect_existing_source(source_json)
    if completeness["issues"] and not allow_incomplete_source:
        raise ValueError(
            "Existing JSON is incomplete or unverified: "
            + "; ".join(completeness["issues"])
            + ". Use --allow-incomplete-source only for an explicitly degraded conversion."
        )
    if completeness["issues"]:
        log(
            "WARNING: converting explicitly allowed incomplete/unverified Existing JSON: "
            + "; ".join(completeness["issues"])
        )

    if install_obsidian_plugins:
        _install_obsidian_plugins_for_format(
            output_format=output_format,
            vault_root=vault_root,
            advanced_canvas_source_plugins_dir=advanced_canvas_source_plugins_dir,
            advanced_canvas_version=advanced_canvas_version,
            log=log,
        )

    selected_scale, scale_context = resolve_scale(
        source_json,
        explicit_scale=scale,
        profile=profile,
    )
    log(f"Converting existing JSON through Converter.py at scale={selected_scale:.6f}.")
    canvas_path, share_stats = _convert_board(
        source_json=source_json, target_dir=target_dir, vault_root=vault_root,
        scale=selected_scale, min_font_px=min_font_px, theme=theme,
        text_style_mode=text_style_mode, output_format=output_format,
        attachment_dir=attachment_dir, share_attachments=share_attachments,
        complete=completeness.get("complete") is True, log=log,
    )

    return PipelineResult(
        source_json=source_json,
        canvas_path=canvas_path,
        item_count=len(payload.get("items", []))
        if isinstance(payload, dict) and isinstance(payload.get("items"), list)
        else 0,
        asset_stats={},
        source_surface=payload.get("source_surface", "") if isinstance(payload, dict) else "",
        read_limits=source_read_limits(payload),
        comment_count=len(payload["comments"])
        if isinstance(payload, dict) and isinstance(payload.get("comments"), list)
        else 0,
        scale=selected_scale,
        scale_context=scale_context,
        messages=messages,
        completeness=completeness,
        output_kind="canvas",
        attachment_share_stats=share_stats,
    )


