"""Presentation policy for selecting live desktop export sources."""

from pathlib import Path

SDK_AUTO = "Automatically"
SDK_FILE = "From file…"
SDK_AUTO_HINT = "Keep this window and the board open. If prompted by the browser for miro.com, allow local network access for this app. If nothing happens for 20 seconds, open Miro Full Exporter from More apps on the board. No download is needed. The app requests original images and waits up to 5 minutes per board."
WITH_MCP = "REST + Web SDK + MCP"
MCP_ONLY = "MCP only (snapshot)"
MCP_HINT = "MCP adds a separate record of comments, SVG, images and access roles. Sign in to the board team in the browser. Up to 40 tool calls per board. If access is denied, the previous export stays intact."
MCP_ONLY_HINT = "One board, no REST app or SDK download. Choose Export data and a folder. Sign in to Miro MCP for the board team. The snapshot can include access roles and images. It cannot be converted to Canvas on its own."
REST_AND_SDK = "REST + Web SDK (recommended)"
REST_ONLY = "REST only (less data)"
REST_COVERAGE = "REST reads available board objects, members, frames and their contents, groups, connectors, tags and attachments. It requests structured documents in HTML and Markdown. Experimental reads include mind maps, code blocks and accessibility results. Available comments are collected separately. Images may be previews."
SDK_COVERAGE = "Web SDK can add objects, children of frames and groups, missing connectors, styles, geometry, layer order and the exporting app's metadata. For original images, tick the checkbox before Export board. The file can grow considerably. You still need REST for comments and other attachments."
UNION_COVERAGE = "REST + Web SDK: combines both sources without duplicating shared items; REST values take priority and Web SDK fills empty fields and adds its own items. This is the default. A verified whole-board Web SDK JSON is required; the program will not silently fall back to REST."
LIMITS = "Current limits: some tables, Kanban and unsupported widgets may expose only geometry. SDK metadata is limited to the exporting app; unavailable reads are recorded. Comment replies are checked against returned counts and continuation links; coverage of all resolved threads remains unverified. REST + Web SDK captures more sources, but is not proof of all public-API data."
OUTPUT_COVERAGE = "JSON preserves the captured source data and provenance. Canvas displays what its format and converter support; an item can remain in JSON even when it cannot be shown in Canvas."
BATCH_HELP = "Choose Automatically for a list. Each board will open in turn. To use a downloaded file, select one board."
SDK_REQUIRED = "From file requires a whole-board JSON. Choose Automatically to receive it directly, or select the downloaded file below."


def websdk_selection_error(*, source_mode, workflow_mode, method, path, allow_missing_assets, automatic=False):
    """Reject implicit source loss before authentication or publication."""
    if source_mode == "Existing JSON" or workflow_mode == "Agent" or method == REST_ONLY:
        return ""
    if method == MCP_ONLY:
        return "Choose one Miro board for an MCP snapshot." if source_mode == "Miro URL list" else ""
    if not automatic and source_mode == "Miro URL list":
        return BATCH_HELP
    if not automatic and not path:
        return SDK_REQUIRED
    if not automatic and not Path(path).is_file():
        return "Choose an existing whole-board Web SDK JSON file."
    if allow_missing_assets:
        return "REST + Web SDK requires complete attachments. Turn off Allow missing assets (degraded), or choose REST only (less data)."
    return ""
