from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.merge_miro_sources import finalize_merged_export, merge_sources
from tests.test_merge_miro_sources import rest_export


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_websdk_export_requires_structurally_complete_capture(tmp_path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required for the Web SDK completeness smoke test")
    result = subprocess.run(
        [
            node,
            str(REPO_ROOT / "tests" / "websdk_capture_completeness_smoke.js"),
            str(REPO_ROOT / "tools" / "miro_websdk_exporter" / "exporter.js"),
            "--print-capture",
        ],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    # A payload accepted by the browser must also pass the actual Python union.
    sdk = json.loads(result.stdout)
    rest = rest_export([{"id": "item-1", "type": "shape", "data": {"content": "REST"}}])
    output = tmp_path / "board.json"
    finalize_merged_export(
        merge_sources(rest, sdk), source_json=tmp_path / "rest.json", output_json=output,
    )
    canonical = json.loads(output.read_text(encoding="utf-8"))
    assert canonical["completeness"]["capture_complete"] is True
    by_id = {item["id"]: item for item in canonical["items"]}
    assert by_id["item-1"]["data"]["content"] == "REST"
    assert by_id["item-1"]["layerIndex"] == 0
    assert by_id["mind-1"]["source_surfaces"] == ["web_sdk"]
