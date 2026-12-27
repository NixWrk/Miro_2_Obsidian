from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from Json_2_Canvas.output_formats import (
    ADVANCED_CANVAS,
    MIRO_CANVAS,
    NATIVE_CANVAS,
    OUTPUT_FORMATS,
    RAW_JSON,
)
from Json_2_Canvas.Scale_engine import DEFAULT_FIT_MARGIN, ViewProfile
from miro2obsidian import application
from miro2obsidian.credential_store import CredentialStoreUnavailable, load_access_token
from scripts.miro_oauth_token import (
    DEFAULT_AUTHORIZE_URL,
    DEFAULT_BROWSER,
    DEFAULT_REDIRECT_URI,
    DEFAULT_SCOPES,
)
from scripts.miro_rest_export_board import resolve_token_from_args
from scripts.obsidian_plugin_setup import ADVANCED_CANVAS_VERSION
from scripts.obsidian_vault_settings import resolve_attachment_dir


def add_auth_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--token-env", default="MIRO_ACCESS_TOKEN")
    parser.add_argument("--oauth", action="store_true")
    parser.add_argument(
        "--stored-token",
        action="store_true",
        help="Use the token saved by the GUI in the OS credential store.",
    )
    parser.add_argument("--oauth-client-id-env", default="MIRO_CLIENT_ID")
    parser.add_argument("--oauth-client-secret-env", default="MIRO_CLIENT_SECRET")
    parser.add_argument("--oauth-redirect-uri", default=DEFAULT_REDIRECT_URI)
    parser.add_argument("--oauth-scopes", default=DEFAULT_SCOPES)
    parser.add_argument("--oauth-authorize-url", default=DEFAULT_AUTHORIZE_URL)
    parser.add_argument(
        "--oauth-token-url", default="https://api.miro.com/v1/oauth/token"
    )
    parser.add_argument("--oauth-timeout-seconds", type=int, default=300)
    parser.add_argument("--oauth-browser", default=DEFAULT_BROWSER)
    parser.add_argument("--oauth-no-open-browser", action="store_true")
    parser.add_argument("--oauth-code")
    parser.add_argument("--oauth-callback-url")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Miro Full Exporter: export Miro board data through REST and Web SDK, "
            "comments, attachments and provenance; optionally create Obsidian Canvas."
        ),
        epilog=("For MCP alone, run miro2obsidian mcp-export --help. Offline checks include "
                "verify-export BOARD.json, verify-mcp FILE.miro-mcp.json and validate BOARD.canvas."),
    )
    parser.add_argument(
        "--existing-json",
        action="store_true",
        help="Convert --source-json directly without contacting Miro.",
    )
    parser.add_argument("--board-id", "--board-url", help="Miro board ID or full https://miro.com/app/board/... link.")
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--source-json", type=Path)
    destination.add_argument("--export-folder", type=Path, help="Save a portable export in this folder, without Canvas.")
    parser.add_argument("--miro-mcp", action="store_true", help="Add independent Miro MCP reads to REST + Web SDK.")
    add_mcp_options(parser)
    source_method = parser.add_mutually_exclusive_group()
    source_method.add_argument(
        "--websdk-json",
        type=Path,
        help="Manually supply a whole-board Web SDK capture.",
    )
    source_method.add_argument(
        "--websdk-auto", action="store_true", help="Open the board and receive its Web SDK data automatically.",
    )
    parser.add_argument("--websdk-timeout", type=float, help="Seconds to wait for the Miro app (default 300, max 1800).")
    parser.add_argument("--websdk-no-open", action="store_true", help="Use an already open board with --websdk-auto.")
    source_method.add_argument(
        "--rest-only", action="store_true",
        help="Explicitly export less data using REST without Web SDK; board-only data may be absent.",
    )
    parser.add_argument("--target-dir", type=Path, help="Canvas destination; required for Canvas formats.")
    parser.add_argument("--vault-root", type=Path, help="Obsidian vault; required for Canvas formats.")
    parser.add_argument(
        "--scale", type=float, help="Explicit converter scale. Defaults to auto scale."
    )
    parser.add_argument(
        "--scale-mode", choices=["balanced", "overview", "readable"], default="balanced"
    )
    parser.add_argument("--viewport-width", type=int, default=1920)
    parser.add_argument("--viewport-height", type=int, default=1080)
    parser.add_argument("--min-zoom", type=float, default=0.12)
    parser.add_argument("--fit-margin", type=float, default=DEFAULT_FIT_MARGIN)
    parser.add_argument("--min-node-width", type=int, default=60)
    parser.add_argument("--min-node-height", type=int, default=40)
    parser.add_argument("--min-font-px", type=int, default=8)
    parser.add_argument("--theme", choices=["dark", "light"], default="dark")
    parser.add_argument(
        "--text-style-mode", choices=["miro", "obsidian"], default="miro"
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=list(OUTPUT_FORMATS),
        default=None,
        help=(
            "What to write: "
            f"{ADVANCED_CANVAS} (default) is today's Canvas for the Advanced Canvas "
            f"plugin; {NATIVE_CANVAS} is plain JSON Canvas 1.0, no plugin required; "
            f"{MIRO_CANVAS} is for the miro-canvas Obsidian plugin; {RAW_JSON} writes "
            "no board at all, just the canonical Miro export JSON "
            "(not available with --existing-json, whose input already is that JSON)."
        ),
    )
    parser.add_argument("--allow-missing-assets", action="store_true")
    parser.add_argument(
        "--allow-incomplete-source",
        action="store_true",
        help="Allow an explicitly degraded Existing JSON conversion; exits with status 2.",
    )
    parser.add_argument(
        "--stable-items",
        action="store_true",
        help="Use stable v2 items instead of v2-experimental.",
    )
    parser.add_argument("--install-obsidian-plugins", action="store_true")
    parser.add_argument("--advanced-canvas-source-plugins-dir", type=Path)
    parser.add_argument("--advanced-canvas-version", default=ADVANCED_CANVAS_VERSION)
    parser.add_argument(
        "--attachment-dir",
        type=Path,
        help="Override attachment output dir. Defaults to the Obsidian vault Files & Links setting.",
    )
    parser.add_argument(
        "--keep-board-attachments",
        action="store_true",
        help=(
            "Do not fold this board's attachments into the shared "
            "'Miro attachments' store; keep them in the board's own "
            "<board>_files sidecar as before. Use this when a script or "
            "workflow downstream still expects that per-board layout."
        ),
    )
    add_auth_args(parser)
    return parser


def view_profile_from_args(args: argparse.Namespace) -> ViewProfile:
    return ViewProfile(
        width=args.viewport_width,
        height=args.viewport_height,
        min_zoom=args.min_zoom,
        fit_margin=args.fit_margin,
        min_node_w=args.min_node_width,
        min_node_h=args.min_node_height,
        min_font_px=args.min_font_px,
        scale_mode=args.scale_mode,
    )


def verify_export(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="miro2obsidian verify-export",
        description="Check an exported JSON and its attachment folder offline.",
    )
    parser.add_argument("source_json", type=Path)
    source = parser.parse_args(argv).source_json
    try:
        payload, status = application.inspect_existing_source(source)
        if status["issues"]:
            if isinstance(payload, dict) and payload.get("source_surface") == "miro_mcp":
                raise ValueError("Use verify-mcp to check this standalone MCP snapshot.")
            raise ValueError("; ".join(status["issues"]))
    except (ValueError, OSError) as exc:
        print(f"{source}: invalid export: {exc}", file=sys.stderr)
        return 1
    assets = status["assets"]
    checksums = len(assets["files"]) if "files" in assets else "unavailable"
    print(f"source={payload['source_surface']} items={len(payload['items'])} "
          f"comments={len(payload['comments'])} checksums={checksums}")
    print("asset_stats=" + json.dumps(assets["requirements"], sort_keys=True))
    limits = application.source_read_limits(payload)
    if limits:
        print("read_limits=" + json.dumps(limits, sort_keys=True))
    if "miro_mcp" in status:
        print(f"mcp_reads={status['miro_mcp']['successful_calls']} mcp_limitations={status['miro_mcp']['limitations']}")
    print("status=verified")
    return 0


def add_mcp_options(parser):
    parser.add_argument("--mcp-call-limit", type=int, help="Maximum MCP tool calls per board (default 40, max 1000).")
    parser.add_argument("--mcp-no-browser", action="store_true", help="Do not launch a browser for MCP OAuth.")


def _mcp_export(argv) -> int:
    parser = argparse.ArgumentParser(description="Capture Miro MCP evidence only. No REST token or SDK file needed.")
    parser.add_argument("--board-url", "--board-id", required=True)
    parser.add_argument("--export-folder", type=Path, required=True)
    add_mcp_options(parser)
    args = parser.parse_args(argv)
    path, coverage = application.export_mcp_snapshot(
        args.board_url, args.export_folder,
        max_calls=40 if args.mcp_call_limit is None else args.mcp_call_limit,
        interactive=not args.mcp_no_browser, logger=lambda msg: print(msg, file=sys.stderr, flush=True),
    )
    print(f"source=miro_mcp\nsource_json={path}\nboard_complete=false")
    print(f"mcp_reads={coverage['successful_calls']}\nmcp_limitations={coverage['limitations']}")
    print("status=supplemental")
    return 0


def main() -> int:
    try:
        return _run()
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"Export failed. {exc}", file=sys.stderr)
        return 1


def _run() -> int:
    if sys.argv[1:2] == ["mcp-export"]:
        return _mcp_export(sys.argv[2:])
    if sys.argv[1:2] == ["verify-mcp"]:
        from scripts.miro_capability_probe import load_json

        parser = argparse.ArgumentParser(description="Check an independent MCP snapshot offline.")
        parser.add_argument("source", type=Path)
        parser.add_argument("--board-url", "--board-id")
        args = parser.parse_args(sys.argv[2:])
        payload = load_json(args.source)
        application.verify_mcp_snapshot(payload, args.board_url, source_json=args.source)
        print("source=miro_mcp\nboard_complete=false\nstatus=verified")
        return 0
    if sys.argv[1:2] == ["verify-export"]:
        return verify_export(sys.argv[2:])
    if sys.argv[1:2] == ["validate"]:
        from miro2obsidian.validate import main as validate

        return validate(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "websdk-serve":
        from miro2obsidian.websdk_server import main as serve_websdk

        return serve_websdk(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "setup-serve":
        from miro2obsidian.browser_setup import main as serve_setup

        return serve_setup(sys.argv[2:])
    parser = build_parser()
    args = parser.parse_args()
    automatic = getattr(args, "websdk_auto", False)
    use_mcp = getattr(args, "miro_mcp", False)
    if use_mcp and (args.rest_only or args.existing_json or not (automatic or args.websdk_json is not None)):
        parser.error("--miro-mcp requires --websdk-auto or --websdk-json. For MCP alone use mcp-export.")
    if not use_mcp and (getattr(args, "mcp_call_limit", None) is not None or getattr(args, "mcp_no_browser", False)):
        parser.error("MCP options require --miro-mcp or mcp-export")
    if use_mcp and args.mcp_call_limit is not None and not 1 <= args.mcp_call_limit <= 1000:
        parser.error("--mcp-call-limit must be between 1 and 1000")
    folder = getattr(args, "export_folder", None)
    if not automatic and (getattr(args, "websdk_no_open", False) or getattr(args, "websdk_timeout", None) is not None):
        parser.error("--websdk-timeout and --websdk-no-open require --websdk-auto")
    if automatic and (args.existing_json or args.allow_missing_assets):
        parser.error("--websdk-auto requires live export with complete attachments")
    if automatic and args.websdk_timeout is not None and not 0 < args.websdk_timeout <= 1800:
        parser.error("--websdk-timeout must be greater than 0 and at most 1800 seconds")
    if not args.existing_json and args.board_id:
        try:
            args.board_id = application.board_id_from_reference(args.board_id)
        except ValueError as exc:
            parser.error(str(exc))
    if folder is not None:
        if args.existing_json or not args.board_id or args.output_format not in (None, RAW_JSON):
            parser.error("--export-folder requires a live board and supports only raw-json")
        args.output_format = RAW_JSON
        args.source_json = application.folder_source_path(folder, args.board_id)
    args.output_format = args.output_format or ADVANCED_CANVAS
    if args.output_format != RAW_JSON and (args.target_dir is None or args.vault_root is None):
        parser.error("Canvas output requires --target-dir and --vault-root")
    attachment_dir = None if args.output_format == RAW_JSON else (
        args.attachment_dir or resolve_attachment_dir(args.vault_root, args.target_dir)
    )
    if args.existing_json:
        if args.rest_only:
            parser.error("--rest-only cannot be combined with --existing-json")
        if args.stored_token:
            parser.error("--stored-token cannot be combined with --existing-json")
        if args.websdk_json is not None:
            parser.error("--websdk-json cannot be combined with --existing-json")
        if args.allow_missing_assets:
            parser.error(
                "--allow-missing-assets cannot be combined with --existing-json; "
                "use --allow-incomplete-source"
            )
        if args.stable_items:
            parser.error("--stable-items cannot be combined with --existing-json")
        if args.output_format == RAW_JSON:
            parser.error(
                "--format raw-json cannot be combined with --existing-json; "
                "the input file is already the raw Miro export JSON"
            )
        result = application.run_existing_json_pipeline(
            source_json=args.source_json,
            target_dir=args.target_dir,
            vault_root=args.vault_root,
            scale=args.scale,
            view_profile=view_profile_from_args(args),
            min_font_px=args.min_font_px,
            theme=args.theme,
            text_style_mode=args.text_style_mode,
            allow_incomplete_source=args.allow_incomplete_source,
            output_format=args.output_format,
            install_obsidian_plugins=args.install_obsidian_plugins,
            advanced_canvas_source_plugins_dir=args.advanced_canvas_source_plugins_dir,
            advanced_canvas_version=args.advanced_canvas_version,
            attachment_dir=attachment_dir,
            share_attachments=not args.keep_board_attachments,
        )
    else:
        if not args.board_id:
            parser.error("--board-id is required unless --existing-json is used")
        if args.allow_incomplete_source:
            parser.error("--allow-incomplete-source requires --existing-json")
        if not automatic and args.websdk_json is None and not args.rest_only:
            parser.error("Live export requires --websdk-auto or --websdk-json <whole-board.json>. Use --rest-only explicitly for less data.")
        if args.websdk_json is not None and args.allow_missing_assets:
            parser.error(
                "--websdk-json cannot be combined with --allow-missing-assets"
            )
        if args.stored_token and args.oauth:
            parser.error("Choose either --stored-token or --oauth")
        if args.stored_token:
            try:
                token = load_access_token()
            except CredentialStoreUnavailable as exc:
                parser.error(str(exc))
            if not token:
                parser.error("No saved Miro token. Connect once in GUI Code automation mode.")
        else:
            token = resolve_token_from_args(args)
        result = application.run_rest_experimental_pipeline(
            board_id=args.board_id,
            token=token,
            source_json=args.source_json,
            target_dir=args.target_dir,
            vault_root=args.vault_root,
            scale=args.scale,
            view_profile=view_profile_from_args(args),
            min_font_px=args.min_font_px,
            theme=args.theme,
            text_style_mode=args.text_style_mode,
            allow_missing_assets=args.allow_missing_assets,
            prefer_experimental=not args.stable_items,
            websdk_json=args.websdk_json,
            **({
                "miro_mcp": True,
                "mcp_call_limit": args.mcp_call_limit or 40,
                "mcp_interactive": not args.mcp_no_browser,
            } if use_mcp else {}),
            **({"logger": lambda message: print(message, file=sys.stderr, flush=True)} if automatic or use_mcp else {}),
            **({
                "websdk_auto": True,
                "websdk_timeout": args.websdk_timeout or 300,
                "websdk_open_board": not args.websdk_no_open,
            } if automatic else {}),
            output_format=args.output_format,
            install_obsidian_plugins=args.install_obsidian_plugins,
            advanced_canvas_source_plugins_dir=args.advanced_canvas_source_plugins_dir,
            advanced_canvas_version=args.advanced_canvas_version,
            attachment_dir=attachment_dir,
            share_attachments=not args.keep_board_attachments,
        )
    output_label = "json" if result.output_kind == "raw_json" else "canvas"
    print(f"items={result.item_count}")
    print(f"comments={result.comment_count}")
    if result.source_surface:
        print(f"source={result.source_surface}")
    print(f"source_json={result.source_json}")
    print(f"{output_label}={result.canvas_path}")
    if result.output_kind == "canvas":
        print(f"scale={result.scale:.6f}")
    else:
        files = result.completeness.get("assets", {}).get("files")
        if isinstance(files, dict):
            print(f"checksums={len(files)}")
    print("asset_stats=" + json.dumps(result.asset_stats, sort_keys=True))
    if "miro_mcp" in result.completeness:
        print(f"mcp_reads={result.completeness['miro_mcp']['successful_calls']}")
    if result.read_limits:
        print("read_limits=" + json.dumps(result.read_limits, sort_keys=True))
    if result.attachment_share_stats:
        print(
            "attachment_share_stats="
            + json.dumps(result.attachment_share_stats, sort_keys=True)
        )
    for message in result.messages[-8:]:
        print(f"log={message}")
    if application.pipeline_result_is_degraded(result):
        print("status=degraded")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
