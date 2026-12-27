"""Exercise the actual HTTP client, collector and publication with a fictional Miro service."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sys
from copy import deepcopy
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

import pytest
import requests

from miro2obsidian import application, miro_mcp_client as transport
from miro2obsidian.export_methods import MCP_ONLY, WITH_MCP
from miro2obsidian.miro_mcp import capture_mcp, validate_capture
from scripts import miro_pipeline
from scripts.merge_miro_sources import validate_canonical_export
from tests.test_portable_export import PNG, export_board, run_desktop_worker, snapshot

URL = "https://miro.com/app/board/board-1/"
SCHEMAS = {
    "canvas_search": {"board_id": {}, "mode": {"enum": ["overview"]}},
    "comment_list_comments": {"boardId": {}, "cursor": {}},
    "board_get_space": {"boardUrl": {}},
    "content_item_list_roles": {"contentItemId": {}, "contentItemType": {"enum": ["BOARD"]}},
    "canvas_read_as_svg": {"boardId": {}, "itemIds": {"maxItems": 25}},
    "image_get_data": {"boardId": {}, "itemId": {}},
    "board_update_metadata": {"boardId": {}},
}


def reply(data=None, *, status=200, headers=None, sse=False):
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = "text/event-stream; charset=utf-8" if sse else "application/json"
    response.headers.update(headers or {})
    body = json.dumps(data)
    if sse:
        body = ': ping\r\n\r\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\r\n\r\ndata: ' + body + "\r\n\r\n"
    response.raw = io.BytesIO(body.encode())
    return response


class Miro:
    def __init__(self):
        self.calls = []
        self.closed = False
        self.fail = None
        self.schemas = deepcopy(SCHEMAS)
        self.authorized = False
        self.resource = transport.ENDPOINT
        self.challenge = None

    def close(self):
        pass

    def request(self, method, url, *, json=None, **options):
        assert not options["allow_redirects"] and options["stream"]
        if url != transport.ENDPOINT:
            return self.oauth(url, json, options)
        headers = options["headers"]
        if self.fail:
            return reply({"error": "must not echo"}, status=self.fail)
        if headers.get("Authorization") != "Bearer synthetic-mcp":
            return reply(status=401, headers={"WWW-Authenticate": 'Bearer resource_metadata="https://mcp.miro.com/resource"'})
        self.authorized = True
        if method == "DELETE":
            self.closed = True
            return reply(status=204)
        operation = json["method"]
        if operation != "initialize":
            assert headers["Mcp-Session-Id"] == "synthetic-session"
            assert headers["MCP-Protocol-Version"] == "2025-06-18"
        if operation == "initialize":
            result = {"protocolVersion": "2025-06-18"}
        elif operation == "notifications/initialized":
            return reply(status=202)
        elif operation == "tools/list":
            tools = [{"name": name, "inputSchema": {"type": "object", "properties": props}}
                     for name, props in self.schemas.items()]
            result = {"tools": tools[1:]} if json["params"] else {"tools": tools[:1], "nextCursor": "page2"}
        else:
            assert operation == "tools/call"
            name, args = json["params"]["name"], json["params"]["arguments"]
            self.calls.append((name, args))
            result = self.read(name, args)
        return reply({"jsonrpc": "2.0", "id": json["id"], "result": result},
                     headers={"Mcp-Session-Id": "synthetic-session"}, sse=operation == "tools/call")

    def read(self, name, args):
        assert name in transport.READ_TOOLS
        if name == "canvas_search":
            assert args == {"board_id": "board-1", "mode": "overview"}
            return {"structuredContent": {"boardId": "board-1", "items": [
                {"id": "pic", "type": "image"}, {"id": "extra", "type": "sticky_note", "text": "MCP only"}],
                "access_token": "must not echo", "_meta": {"private": "must not echo"}}}
        if name == "comment_list_comments":
            if args.get("cursor"):
                return {"content": [{"type": "text", "text": '{"comments":[{"commentId":"other","text":"More"}]}'}]}
            return {"structuredContent": {"comments": [{"id": "thread", "text": "Observation"}], "nextCursor": "p2"}}
        if name == "canvas_read_as_svg":
            assert "extra" in args["itemIds"]
            return {"content": [{"type": "text", "text": '<svg><g data-miro-id="extra"/></svg>'}]}
        if name == "image_get_data":
            assert args["itemId"] == "pic"
            return {"content": [{"type": "image", "mimeType": "image/png", "data": base64.b64encode(PNG).decode()}]}
        if name == "content_item_list_roles":
            assert args == {"contentItemId": "board-1", "contentItemType": "BOARD"}
            return {"structuredContent": {"roles": [{"role": "viewer"}]}}
        assert args == {"boardUrl": URL}
        return {"structuredContent": {"space": "Demo"}}

    def oauth(self, url, body, options):
        assert not options.get("headers", {}).get("Authorization")
        path = urlsplit(url).path
        if path == "/resource":
            return reply({"resource": self.resource, "authorization_servers": ["https://miro.com/oauth"]})
        if path == "/.well-known/oauth-authorization-server/oauth":
            return reply({"issuer": "https://miro.com/oauth", "code_challenge_methods_supported": ["S256"],
                          "registration_endpoint": "https://miro.com/register",
                          "token_endpoint": "https://miro.com/token", "authorization_endpoint": "https://miro.com/login"})
        if path == "/register":
            assert body["token_endpoint_auth_method"] == "none"
            return reply({"client_id": "mock-client"}, status=201)
        assert path == "/token"
        data = options["data"]
        assert data["resource"] == transport.ENDPOINT
        digest = hashlib.sha256(data["code_verifier"].encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == self.challenge
        assert data["code"] == "one-time-synthetic"
        return reply({"token_type": "bearer", "access_token": "synthetic-mcp"})

    def browser(self, url):
        query = parse_qs(urlsplit(url).query)
        assert query["code_challenge_method"] == ["S256"] and query["resource"] == [transport.ENDPOINT]
        self.challenge = query["code_challenge"][0]
        callback = query["redirect_uri"][0]
        assert urlsplit(callback).hostname == "127.0.0.1"
        with build_opener(ProxyHandler({})).open(
            callback + "?" + urlencode({"state": query["state"][0], "code": "one-time-synthetic"}), timeout=5,
        ) as response:
            assert response.status == 200
        return True


@pytest.fixture
def miro(monkeypatch):
    service = Miro()
    monkeypatch.setenv("MIRO_MCP_ACCESS_TOKEN", "synthetic-mcp")
    monkeypatch.setattr(transport, "requests", type("Stub", (), {
        "Session": lambda: service, "RequestException": requests.RequestException,
    }))
    monkeypatch.setattr(transport.webbrowser, "open", lambda *_: pytest.fail("unexpected sign-in"))
    return service


def test_automatic_three_sources_with_chromium(tmp_path, miro):
    from tests.test_automatic_export import automatic_export

    path = automatic_export(tmp_path, with_mcp=True)
    data, status = application.inspect_existing_source(path)
    assert status["verified"] and status["miro_mcp"]["successful_calls"] == 7
    assert data["source_metadata"]["miro_mcp"]["coverage"]["observed_comment_ids"] == ["other", "thread"]


def test_three_sources_verified_after_move(tmp_path, miro):
    path = export_board(tmp_path / "folder", with_mcp=True)
    assert miro.closed and len(miro.calls) == 7
    path.parent.rename(tmp_path / "copy")
    path = tmp_path / "copy" / path.name
    payload, checked = application.inspect_existing_source(path)
    assert checked["verified"] and checked["miro_mcp"]["limitations"] == 0
    assert payload["completeness"]["board_complete"] is False
    assert payload["source_metadata"]["miro_mcp"]["coverage"]["successful_calls"] == 7
    assert "must not echo" not in path.read_text(encoding="utf-8")
    assert payload["provenance"]["miro_mcp"]["item_ids_only_in_mcp"] == ["extra"]
    assert payload["provenance"]["miro_mcp"]["comment_ids_only_in_mcp"] == ["other"]
    assert "extra" not in {i["id"] for i in payload["items"]}
    assert miro_pipeline.verify_export([str(path)]) == 0
    image, = path.parent.rglob("mcp-*.png")
    assert image.read_bytes() == PNG
    assert len(list(path.parent.rglob("*.svg.txt"))) == 1
    assert len(list(path.parent.rglob("*comments.txt"))) == 2
    image.write_bytes(PNG[:-1] + bytes([PNG[-1] ^ 1]))
    assert miro_pipeline.verify_export([str(path)]) == 1
    image.write_bytes(PNG)
    for key in ("source_metadata", "provenance", "completeness"):
        bad = deepcopy(payload)
        del bad[key]["miro_mcp"]
        with pytest.raises(ValueError, match="MCP"):
            validate_canonical_export(bad)
    payload["source_metadata"]["miro_mcp"]["calls"][0]["result"]["structuredContent"]["items"].clear()
    with pytest.raises(ValueError, match="checksum"):
        validate_canonical_export(payload)


def test_oauth_pkce_and_mcp_without_rest(tmp_path, miro, monkeypatch, capsys):
    monkeypatch.delenv("MIRO_MCP_ACCESS_TOKEN")
    monkeypatch.setenv("MIRO_ACCESS_TOKEN", "must-not-be-sent")
    monkeypatch.setattr(transport.webbrowser, "open", miro.browser)
    with patch.object(sys, "argv", ["app", "mcp-export", "--board-url", URL, "--export-folder", str(tmp_path)]):
        assert miro_pipeline.main() == 0
    assert miro.authorized and miro.challenge and miro.closed
    file, = tmp_path.rglob("*.json")
    with patch.object(sys, "argv", ["app", "verify-mcp", str(file), "--board-url", URL]):
        assert miro_pipeline.main() == 0
    assert "synthetic-mcp" not in file.read_text(encoding="utf-8")
    assert "synthetic-mcp" not in str(capsys.readouterr())
    payload = json.loads(file.read_bytes())
    with pytest.raises(ValueError, match="board ID"):
        validate_capture(payload, "different")
    assert application.inspect_existing_source(file)[1]["issues"]


@pytest.mark.parametrize("error", [401, 403, 429, 500])
def test_failure_never_replaces_a_previous_export(tmp_path, miro, error, capsys):
    destination = tmp_path / "export"
    export_board(destination)
    previous = snapshot(destination)
    miro.fail = error
    with pytest.raises(AssertionError):
        export_board(destination, with_mcp=True)
    assert snapshot(destination) == previous
    out = capsys.readouterr()
    assert "Miro MCP" in out.err and "must not echo" not in out.err
    with pytest.raises(transport.MiroMcpError):
        application.export_mcp_snapshot(URL, destination, interactive=False)
    assert snapshot(destination) == previous


def test_reject_foreign_resource_and_cross_board(miro, monkeypatch):
    monkeypatch.delenv("MIRO_MCP_ACCESS_TOKEN")
    miro.resource = "https://other.invalid"
    with pytest.raises(transport.MiroMcpError, match="resource"):
        application.read_mcp_source(URL)
    assert not miro.calls
    monkeypatch.setenv("MIRO_MCP_ACCESS_TOKEN", "synthetic-mcp")
    monkeypatch.setattr(miro, "read", lambda *_: {"structuredContent": {"boardId": "different"}})
    with pytest.raises(ValueError, match="different board"):
        application.read_mcp_source(URL)


def test_missing_schema_and_tool_budget_are_explicit(miro):
    del miro.schemas["board_get_space"]
    miro.schemas["comment_list_comments"] = {"query": {}}
    with transport.MiroMcpClient() as client:
        assert "board_update_metadata" not in client.tools
        with pytest.raises(transport.MiroMcpError):
            client.call("board_update_metadata", {})
        data = capture_mcp(client, "board-1", max_calls=1)
    assert len(miro.calls) == 1
    assert data["coverage"]["board_complete"] is False
    assert {"budget", "unavailable"} <= {i["reason"] for i in data["issues"]}
    validate_capture(data, "board-1")


def test_partial_results_preserve_issues_and_do_not_repeat_cursor(miro, monkeypatch):
    original_read = miro.read

    def incomplete(name, args):
        if name == "comment_list_comments":
            return {"structuredContent": {"nextCursor": "again", "comments": [{"id": "x", "text": "first"}]}}
        if name == "board_get_space":
            return {"isError": True, "content": [{"type": "text", "text": "must not echo"}]}
        return original_read(name, args)

    monkeypatch.setattr(miro, "read", incomplete)
    result = application.read_mcp_source(URL)
    assert result["coverage"]["by_tool"]["comment_list_comments"] == 2
    assert {e["reason"] for e in result["issues"]} == {"failed", "pagination"}
    assert "must not echo" not in json.dumps(result)
    validate_capture(result, "board-1")


def test_no_board_bound_tools_no_snapshot(miro, tmp_path):
    miro.schemas = {"canvas_search": {"query": {}}, "board_update_metadata": {"boardId": {}}}
    with pytest.raises(transport.MiroMcpError, match="no readable"):
        application.export_mcp_snapshot(URL, tmp_path)
    assert not miro.calls and not list(tmp_path.iterdir())


def test_mcp_standalone_sidecar_is_required(tmp_path, miro):
    path, _ = application.export_mcp_snapshot(URL, tmp_path)
    image, = tmp_path.rglob("*.png")
    image.unlink()
    with patch.object(sys, "argv", ["app", "verify-mcp", str(path)]):
        assert miro_pipeline.main() == 1


@pytest.mark.parametrize("args", [["--rest-only", "--miro-mcp"], ["--existing-json", "--miro-mcp"],
                                  ["--websdk-auto", "--miro-mcp", "--mcp-call-limit", "0"],
                                  ["--websdk-auto", "--mcp-no-browser"]])
def test_mcp_invalid_cli_never_authenticates(args, tmp_path):
    with (
        patch.object(sys, "argv", ["app", "--board-url", URL, "--export-folder", str(tmp_path), *args]),
        patch.object(miro_pipeline, "resolve_token_from_args") as authorize,
        pytest.raises(SystemExit) as exc,
    ):
        miro_pipeline.main()
    assert exc.value.code == 2
    authorize.assert_not_called()


def test_no_browser_does_not_send_rest_credentials(miro, monkeypatch):
    monkeypatch.delenv("MIRO_MCP_ACCESS_TOKEN")
    monkeypatch.setenv("MIRO_ACCESS_TOKEN", "synthetic-rest")
    with pytest.raises(transport.MiroMcpError, match="separate sign-in"):
        application.read_mcp_source(URL, interactive=False)
    assert not miro.authorized


@pytest.mark.skipif(os.name != "nt", reason="Native GUI requires a Windows display")
@pytest.mark.parametrize("method", [MCP_ONLY, WITH_MCP])
def test_desktop_mcp_sources(tmp_path, monkeypatch, miro, method):
    import Miro_2_Obsidian_GUI as gui

    monkeypatch.setenv("MIRO2OBSIDIAN_UI_SETTINGS", str(tmp_path / "ui.json"))
    monkeypatch.setattr(gui, "show_error_later", lambda *_: None)
    app = gui.MiroPipelineApp()
    app.withdraw()
    try:
        app.export_method.set(method)
        app.source_mode.set("Miro URL")
        app.guided.source_changed("Miro URL")
        if method == MCP_ONLY:
            assert not app.websdk_choice.winfo_manager()
            assert not any(c.winfo_manager() for c in app.url_frame.winfo_children()
                           if getattr(c, "_original_text", "") in {"Authenticate", "Set up Miro app"})
            app.board_id.insert(0, URL)
            app.target_dir.insert(0, str(tmp_path / "out"))
            monkeypatch.setattr(app, "_token", lambda: pytest.fail("REST was used for MCP only"))
            run_desktop_worker(app)
            path, = (tmp_path / "out").rglob("*.json")
            application.verify_mcp_snapshot(json.loads(path.read_bytes()))
        else:
            monkeypatch.setattr(app, "_token", lambda: "synthetic")
            path = export_board(tmp_path / "out", desktop=app)
            assert application.inspect_existing_source(path)[1]["miro_mcp"]["successful_calls"] == 7
        assert miro.closed
    finally:
        app.destroy()
