"""Handle opt-in SDK originals, only in the export's staging directory."""

import base64
import hashlib
from pathlib import Path

from Miro_2_Json.miro_downloader import _looks_like_image, downloaded_file_error
from scripts.miro_export_bundle import sidecar_path


_SUFFIX = {
    "png": "png", "jpg": "jpg", "jpeg": "jpg", "gif": "gif", "webp": "webp",
    "bmp": "bmp", "svg+xml": "svg", "avif": "avif", "tiff": "tiff", "heic": "heic",
    "heif": "heif", "vnd.microsoft.icon": "ico",
}


def decode_original(value):
    if not isinstance(value, str):
        raise ValueError("Invalid Web SDK image data URL.")
    header, _, data = value.partition(",")
    suffix = _SUFFIX.get(header.lower().removeprefix("data:image/").removesuffix(";base64"))
    if not suffix or not header.lower().startswith("data:image/") or not header.lower().endswith(";base64"):
        raise ValueError("Unsupported Web SDK image data URL.")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError("Invalid Web SDK image encoding.") from None
    if not _looks_like_image(raw[:4096]):
        raise ValueError("Invalid Web SDK image signature.")
    return suffix, raw


def image_originals(sdk):
    enrichment = sdk.get("provenance", {}).get("read_enrichment") or {}
    return enrichment.get("image_originals", {})


def validate_originals(enrichment, items):
    originals = enrichment.get("image_originals")
    captured = {entry.get("item_id") for entry in enrichment["outcomes"]
                if entry["method"] == "image.getDataUrl:original" and entry["status"] == "captured"
                and isinstance(entry.get("item_id"), str)}
    if "image_originals" not in enrichment and not captured:
        return
    expected = {str(item["id"]) for item in items if item.get("type") == "image"}
    if not isinstance(originals, dict) or set(originals) != expected or captured != expected:
        raise ValueError("Web SDK image originals do not match the captured images.")
    for data in originals.values():
        decode_original(data)


def check_original_files(payload, inventory):
    """Bind the SDK evidence to every file marked as materialized from it."""
    originals = image_originals(payload["source_metadata"]["web_sdk"])
    for item in payload["items"]:
        if item.get("asset_variant") != "web_sdk_original":
            continue
        key = str(item.get("id") or "")
        info = inventory.get(item.get("local_name"))
        if item.get("type") != "image" or key not in originals or not info:
            raise ValueError("Missing Web SDK image source or file.")
        _, raw = decode_original(originals[key])
        if info["sha256"] != hashlib.sha256(raw).hexdigest():
            raise ValueError("Web SDK image bytes do not match the exported file.")


def save_originals(items, originals, output_path: Path):
    """Keep prior REST files untouched. Derive new names only from trusted suffixes and hashes."""
    saved = []
    for item in items:
        key = str(item.get("id") or "")
        if item.get("type") != "image" or key not in originals or item.get("local_name"):
            continue
        suffix, raw = decode_original(originals[key])
        directory = sidecar_path(output_path)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"sdk-{hashlib.sha256(key.encode()).hexdigest()[:24]}.{suffix}"
        with path.open("xb") as file:
            file.write(raw)
        if downloaded_file_error(path, expected_kind="image", expected_size=len(raw)):
            raise ValueError("Invalid Web SDK image file.")
        item.update(local_name=path.name, asset_variant="web_sdk_original")
        saved.append(key)
    return saved
