import base64
from unittest.mock import patch

import pytest
import requests

from Miro_2_Json.public_reads import collect_public_reads
from miro2obsidian.application import source_read_limits
from scripts.merge_miro_sources import finalize_merged_export, merge_sources, validate_websdk_export
from scripts.miro_export_bundle import sidecar_path
from scripts.miro_rest_export_board import export_board_items, verify_export_files
from tests.test_merge_miro_sources import rest_export, websdk_export
from tests.test_miro_downloader_pagination import FakeResponse, FakeSession
from tests.test_portable_export import PNG


def test_supplemental_reads_wait_for_rate_limit_reset():
    class Session(FakeSession):
        def get(self, url, params=None, timeout=30):
            reply = super().get(url, params, timeout)
            if url.endswith("/items"):
                reply.headers = {"X-RateLimit-Remaining": "50", "X-RateLimit-Reset": "1020"}
            return reply

    session = Session([*({"data": []} for _ in range(8)), {"id": "board-1"}])
    with patch("requests.Session", return_value=session), patch("time.time", return_value=1000), patch("time.sleep") as wait:
        export_board_items(board_id="board-1", token="synthetic", prefer_experimental=False)
    wait.assert_called_once_with(21)


@pytest.mark.parametrize("status,partial", [(404, False), (403, False), (404, True)])
def test_legacy_collection_uses_documented_filter_only_if_route_absent(status, partial):
    class Session(FakeSession):
        def get(self, url, params=None, timeout=30):
            if url.endswith("/frames"):
                if partial and "cursor" not in params:
                    return FakeResponse({"data": [{"id": "frame", "type": "frame"}], "cursor": "next"})
                error = FakeResponse({})
                error.status_code = status
                return error
            return super().get(url, params, timeout)

    session = Session([*({"data": []} for _ in range(8)), {"id": "board-1"}])
    meta = {}
    with patch("requests.Session", return_value=session):
        def export():
            return export_board_items(board_id="board-1", token="synthetic", metadata=meta, prefer_experimental=False)
        if status == 403 or partial:
            with pytest.raises(requests.HTTPError):
                export()
            return
        export()
    routes = meta["endpoint_export"]["read_details"]["collection_routes"]
    assert routes == {"frames": {"status": 404, "captured_with": "items(v2-type:frame)"}}
    assert any(url.endswith("/items") and params.get("type") == "frame" for url, params in session.calls)


def test_supplemental_collections_and_variants_survive_rest_deduplication():
    frame = {"type": "frame", "id": "frame"}
    doc = {"type": "doc_format", "id": "doc"}
    code = {"type": "code", "id": "code"}
    sticky = {"type": "sticky_note", "id": "sticky"}
    session = FakeSession([
        {"data": [frame]}, *({"data": []} for _ in range(7)), {"id": "board-1"}, {"data": []},
        {"data": [doc]}, {"data": [code], "cursor": "next"}, {"data": []},
        {"truncated": True, "checkedCount": 1, "failedCount": 0, "skippedCount": 0, "results": []},
        {"data": [sticky]}, frame, frame, doc,
        {**doc, "data": {"contentType": "html", "content": "<p>text</p>"}},
        {**doc, "data": {"contentType": "markdown", "content": "text"}},
        {**code, "data": {"code": "print(1)"}}, sticky, sticky,
        {"tags": [{"id": "tag", "title": "Priority"}]},
    ])
    meta = {}
    with patch("requests.Session", return_value=session):
        result = export_board_items(board_id="board-1", token="synthetic", metadata=meta)
    assert not session.payloads
    by_id = {i["id"]: i for i in result}
    assert by_id["sticky"]["tagIds"] == ["tag"]
    assert by_id["tag"]["title"] == "Priority"
    assert by_id["code"]["data"]["code"] == "print(1)"
    assert by_id["doc"]["data"]["markdown"] == "text"
    assert by_id["doc"]["data"]["html"] == "<p>text</p>"
    assert len(by_id["doc"]["source_provenance"]["original_items"]) == 4
    reads = meta["endpoint_export"]["read_details"]["public_reads"]
    assert reads["docs"]["doc"]["markdown"]["data"]["contentType"] == "markdown"
    assert reads["frame_members"] == {"frame": ["sticky"]}
    assert any(q.get("parent_item_id") == "frame" for _, q in session.calls)
    assert any(url.endswith("/code_widgets") and q.get("cursor") == "next" for url, q in session.calls)
    assert [q["textContentType"] for url, q in session.calls if url.endswith("/docs/doc")] == ["html", "markdown"]
    assert source_read_limits({"provenance": {"items": meta}}) == {"accessibility_truncated": 1}


def supplemental(get):
    return collect_public_reads(items=[{"id": "test", "type": "text"}], stable="stable",
                                experimental="experimental", use_experimental=False, pages=None, get=get, log=None)


@pytest.mark.parametrize("status", [403, 404, 401, 429, 500])
def test_denied_optional_details_reported_and_other_failures_stop(status):
    def denied(*_):
        response = requests.Response()
        response.status_code = status
        response.raise_for_status()

    if status in {403, 404}:
        evidence = supplemental(denied)
        assert evidence["unavailable"] == [{"source": key + ":test", "status": status}
                                            for key in ("item_detail", "text_detail")]
    else:
        with pytest.raises(requests.HTTPError):
            supplemental(denied)


def test_wrong_identity_is_fatal():
    with pytest.raises(RuntimeError, match="different item"):
        supplemental(lambda *_: {"id": "other", "type": "text"})


def image_capture():
    sdk = websdk_export([{"id": "image", "type": "image"}])
    sdk["provenance"]["read_enrichment"] = {
        "revision": "20261006-read-enrichment", "complete": True, "errors": [],
        "outcomes": [{"method": "image.getDataUrl:original", "item_id": "image", "status": "captured"}],
        "image_originals": {"image": "data:image/png;base64," + base64.b64encode(PNG).decode()},
    }
    return sdk


def test_sdk_only_image_in_offline_merge(tmp_path):
    source, target = tmp_path / "rest.json", tmp_path / "merged.json"
    merged = merge_sources(rest_export([]), image_capture())
    with patch("requests.get", side_effect=AssertionError("unexpected network")):
        result = finalize_merged_export(merged, source_json=source, output_json=target)
    picture, = result["items"]
    assert picture["asset_variant"] == "web_sdk_original"
    assert (sidecar_path(target) / picture["local_name"]).read_bytes() == PNG
    assert result["provenance"]["assets"]["web_sdk_originals"] == ["image"]
    verify_export_files(result, target)
    result["source_metadata"]["web_sdk"]["provenance"]["read_enrichment"]["image_originals"]["image"] = (
        "data:image/png;base64," + base64.b64encode(PNG + b"changed").decode())
    with pytest.raises(ValueError, match="Web SDK image bytes"):
        verify_export_files(result, target)


@pytest.mark.parametrize("originals", [{}, {"image": "data:image/png;base64,Zg=="}, {"../evil": "oops"}])
def test_invalid_sdk_original_rejected_before_publication(originals):
    sdk = image_capture()
    sdk["provenance"]["read_enrichment"]["image_originals"] = originals
    with pytest.raises(ValueError, match="Web SDK image"):
        validate_websdk_export(sdk)
