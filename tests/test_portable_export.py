"""Exercise the actual exporter, merge, disk publication and offline import together."""

import hashlib
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from miro2obsidian import agent_runner, application
from miro2obsidian.schema import validate_board
from scripts import miro_pipeline
from scripts.merge_miro_sources import finalize_merged_export, merge_sources, validate_canonical_export
from scripts.miro_export_bundle import sidecar_path
from tests.test_merge_miro_sources import rest_export, websdk_export
from tests.test_miro_comment_probe import FakeResponse, FakeSession as CommentSession
from tests.test_miro_downloader_pagination import FakeSession as ItemSession


PNG = (Path(__file__).parent / "fixtures" / "basic_text" / "expected.render.png").read_bytes()
IMAGE_URL = "https://example.test/picture.png"


def export_board(folder: Path, *, embed=False, preview_only=False, desktop=None,
                 mode="Miro URL", stable=False, rest_only=False, stored=False, panel_capture=None, oauth=(),
                 automatic=False, with_mcp=False):
    """Only the account connection and HTTP responses are simulated."""
    source = folder / "Доска 1.json"
    sdk = folder.parent / "sdk.json"
    if not (automatic or rest_only or panel_capture):
        sdk.write_text(json.dumps(websdk_export([
            {"id": "a", "type": "text", "content": "SDK", "x": 40, "y": 25, "width": 100, "height": 50},
            {"id": "b", "type": "sticky_note", "content": "SDK only", "x": 250, "y": 25, "width": 100, "height": 100},
        ])), encoding="utf-8")
    if panel_capture:
        sdk = panel_capture
    items = [
        {"id": "a", "type": "text", "data": {"content": "REST"}},
        {"id": "pic", "type": "image", "data": {"imageUrl": IMAGE_URL, "title": "image.png"},
         "position": {"x": 0, "y": 200}, "geometry": {"width": 125, "height": 70}},
    ]
    if embed:
        items.append({
            "id": "video", "type": "embed", "position": {"x": 500, "y": 500},
            "geometry": {"width": 160, "height": 90},
            "data": {"url": "https://example.test/video", "previewUrl": "https://example.test/missing.png"},
        })
    item_session = ItemSession([
        {"data": items[:1], "cursor": "page2"}, {"data": items[1:]},
        *({"data": []} for _ in range(7)), {"id": "board-1", "name": "Demo"},
        *([] if stable else [
            {"data": []}, {"data": []}, {"data": []},
            {"checkedCount": 2, "failedCount": 0, "skippedCount": 0, "truncated": False, "results": []},
        ]),
        *({"id": item["id"], "type": item["type"]} for item in items for _ in range(2)),
    ])
    thread = {
        "id": "thread", "text": "Question", "replyCount": 2, "position": {"x": 300, "y": 0},
        "replies": {"data": [{"id": "first", "text": "First answer"}], "total": 2,
                    "links": {"next": "/v2/boards/board-1/comments/thread/messages?cursor=2"}},
    }
    comments = CommentSession([
        FakeResponse({}, status_code=400), FakeResponse({"data": [thread]}),
        FakeResponse({}, status_code=404),
        FakeResponse({"data": [{"id": "second", "text": "Next page answer"}], "total": 2}),
    ])

    def download(url, **kwargs):
        response = requests.Response()
        response.status_code = 200 if url.partition("?")[0] == IMAGE_URL else 404
        if preview_only and "format=original" in url:
            response.status_code = 404
        response.headers["Content-Type"] = "image/png"
        response._content = PNG
        response._content_consumed = True
        return response

    sessions = [item_session, comments]
    if mode == "Miro URL list":
        from copy import deepcopy

        second = deepcopy(item_session)
        second.payloads[9]["id"] = "board-2"
        sessions.extend([second, CommentSession([
            FakeResponse({}, status_code=400), FakeResponse({}, status_code=400), FakeResponse({"data": []}),
        ])])
    if automatic:
        source = application.folder_source_path(folder, "board-1")
        method = ["--board-url", "https://miro.com/app/board/board-1/?view=demo",
                  "--export-folder", str(folder), "--websdk-auto", "--websdk-timeout", "10"]
    else:
        method = ["--board-id", "board-1", "--source-json", str(source), "--format", "raw-json",
                  *(["--rest-only"] if rest_only else ["--websdk-json", str(sdk)])]
    with (
        patch.object(sys, "argv", ["miro2obsidian", *method, *(["--miro-mcp"] if with_mcp else []),
                                   *(["--stable-items"] if stable else []), *(["--stored-token"] if stored else []),
                                   "--token-env", "MIRO2OBSIDIAN_OFFLINE_TEST", *oauth]),
        patch.dict(os.environ, {"MIRO2OBSIDIAN_OFFLINE_TEST": "synthetic"}),
        patch.object(miro_pipeline, "load_access_token", return_value="synthetic") as store,
        patch("scripts.miro_oauth_token.config_from_env", return_value=object()),
        patch("scripts.miro_oauth_token.authorize_and_get_token", return_value="synthetic") as interactive,
        patch("scripts.miro_oauth_token.exchange_manual_authorization", return_value="synthetic") as manual,
        patch("requests.Session", side_effect=sessions),
        patch("Miro_2_Json.miro_downloader._download_url_is_allowed", return_value=True),
        patch("requests.get", side_effect=download),
    ):
        if desktop is None:
            assert miro_pipeline.main() == 0
            assert store.call_count == int(stored)
            if oauth:
                if "--oauth-code" in oauth or "--oauth-callback-url" in oauth:
                    manual.assert_called_once()
                    interactive.assert_not_called()
                else:
                    interactive.assert_called_once()
                    assert interactive.call_args.kwargs["open_browser"] == ("--oauth-no-open-browser" not in oauth)
        else:
            desktop.source_mode.set(mode)
            desktop.guided.source_changed(mode)
            if mode == "Miro URL":
                desktop.board_id.insert(0, "https://miro.com/app/board/board-1/")
            elif mode == "Miro account":
                desktop._apply_boards([{"id": "board-1", "name": "Demo"}])
                desktop.update()
                assert desktop.selected_account_board_id == "board-1"
            else:
                listing = folder.parent / "boards.md"
                listing.write_text("[A](https://miro.com/app/board/board-1/)\n[B](https://miro.com/app/board/board-2/)")
                desktop._set_entry(desktop.url_list_path, str(listing))
            if rest_only:
                from Miro_2_Obsidian_GUI import REST_ONLY

                desktop.export_method.set(REST_ONLY)
                desktop.guided.context()
            elif automatic:
                assert desktop.websdk_choice.get() == "Automatically"
                assert not desktop.websdk_path.winfo_manager()
                desktop.websdk_path.insert(0, "ignored-old-file.json")
            else:
                desktop.websdk_choice.set("From file…")
                desktop.guided.context()
                desktop.websdk_path.insert(0, str(sdk))
            desktop.target_dir.insert(0, str(folder))
            # Allow the same per-board time for both isolated browser pages.
            run_desktop_worker(desktop, timeout_ms=30000 if automatic and mode == "Miro URL list" else 15000)
            sources = sorted(folder.rglob("*.json"))
            assert len(sources) == (2 if mode == "Miro URL list" else 1)
            source = sources[0]
    assert not item_session.payloads and not comments.responses
    assert not list(folder.rglob("*.canvas"))
    assert not list(folder.rglob(".obsidian"))
    return source


@pytest.mark.parametrize("oauth", [
    ("--oauth",), ("--oauth", "--oauth-no-open-browser"),
    ("--oauth", "--oauth-code", "synthetic"),
    ("--oauth", "--oauth-callback-url", "http://localhost:8765/callback?code=synthetic"),
])
def test_folder_export_through_cli_authorization_variants(tmp_path, oauth):
    source = export_board(tmp_path / "folder", oauth=oauth)
    assert miro_pipeline.verify_export([str(source)]) == 0


@pytest.mark.parametrize("stable", [False, True])
def test_unattended_rest_only_with_saved_connection(tmp_path, stable):
    source = export_board(tmp_path / "folder", rest_only=True, stored=True, stable=stable)
    payload, check = application.inspect_existing_source(source)
    assert check["verified"] and payload["source_surface"] == "rest"
    assert payload["provenance"]["items"]["requested_items_source"] == (
        "rest_v2" if stable else "rest_v2_experimental")
    assert miro_pipeline.verify_export([str(source)]) == 0


@pytest.mark.skipif(os.name != "nt", reason="Native GUI requires a Windows display")
@pytest.mark.parametrize("workflow,mode,rest_only", [
    ("Manual", "Miro account", False),
    ("Code automation", "Miro URL", False),
    ("Code automation", "Miro account", True),
    ("Code automation", "Miro URL list", True),
])
def test_native_workflows(tmp_path, monkeypatch, workflow, mode, rest_only):
    import Miro_2_Obsidian_GUI as gui

    monkeypatch.setenv("MIRO2OBSIDIAN_UI_SETTINGS", str(tmp_path / "ui.json"))
    monkeypatch.setattr(gui, "show_error_later", lambda *_: None)
    app = gui.MiroPipelineApp()
    app.withdraw()
    try:
        app.workflow_mode.set(workflow)
        app.guided.workflow_changed(workflow)
        with (
            patch.object(gui, "load_access_token", return_value="synthetic") as stored,
            patch.object(gui, "authorize_gui_token", return_value="synthetic") as manual,
            patch.object(gui, "save_access_token", side_effect=AssertionError("unexpected persistent write")),
        ):
            export_board(tmp_path / "folder", desktop=app, mode=mode, rest_only=rest_only)
        assert stored.call_count == int(workflow == "Code automation")
        assert manual.call_count == int(workflow == "Manual")
        sources = list((tmp_path / "folder").rglob("*.json"))
        for path in sources:
            data, check = application.inspect_existing_source(path)
            assert check["verified"]
            assert data["source_surface"] == ("rest" if rest_only else "canonical")
        assert {json.loads(p.read_bytes())["board"]["id"] for p in sources} == (
            {"board-1", "board-2"} if mode == "Miro URL list" else {"board-1"})
    finally:
        app.destroy()


def test_agent_adapter_runs_export_and_validates_actual_folder(tmp_path, monkeypatch):
    monkeypatch.setenv(agent_runner.BROWSER_MODE_ENV, "external")
    adapter = """
import contextlib, io, json, sys
from pathlib import Path
from tests.test_portable_export import export_board
request = json.load(sys.stdin)
assert request['output_format'] == 'raw-json'
assert request['board_url'] == 'https://miro.com/app/board/board-1/'
with contextlib.redirect_stdout(io.StringIO()):
    result = export_board(Path(request['target_dir']))
print(json.dumps(dict(status='complete', artifact_path=str(result), source_json=str(result))))
"""
    target = tmp_path / "agent"
    target.mkdir()
    result = agent_runner.run_agent(
        board_url="https://miro.com/app/board/board-1/", output_format="raw-json",
        target_dir=target, vault_root=target, repo_root=Path(__file__).resolve().parents[1],
        command=[sys.executable, "-c", adapter], timeout_seconds=30,
    )
    assert result.status == "complete"
    assert miro_pipeline.verify_export([str(result.artifact_path)]) == 0


def run_desktop_worker(app, *, timeout_ms=15000):
    """Run the actual worker while Tk processes cross-thread callbacks."""
    app.guided.start()
    assert app.guided.busy
    app.guided.start()  # A second click must not start another worker.
    timeout = app.after(timeout_ms, app.quit)

    def wait_for_result():
        if app.guided.busy:
            app.after(20, wait_for_result)
        else:
            app.quit()

    app.after(20, wait_for_result)
    app.mainloop()
    app.after_cancel(timeout)
    assert not app.guided.busy, app.log.get("1.0", "end")
    assert app.guided.result_frame is not None, app.log.get("1.0", "end")


@pytest.mark.skipif(os.name != "nt", reason="Native GUI requires a Windows display")
def test_desktop_exports_combined_board_and_converts_from_result(tmp_path, monkeypatch):
    import Miro_2_Obsidian_GUI as gui

    monkeypatch.setenv("MIRO2OBSIDIAN_UI_SETTINGS", str(tmp_path / "ui.json"))
    app = gui.MiroPipelineApp()
    app.withdraw()
    monkeypatch.setattr(gui, "show_error_later", lambda *_: None)
    try:
        app.ui.change("language", "ru")
        assert app.guided.guide_file().is_file()
        with patch("webbrowser.open") as opener:
            app.guided.guide.invoke()
            assert opener.call_args.args[0].endswith("start.html#ru")
        with patch.object(app, "_token", return_value="synthetic") as connection:
            source = export_board(tmp_path / "Экспорт", desktop=app)
            connection.assert_called_once()
        controls = app.guided.result_frame.winfo_children()
        assert any("Файлов с контрольными суммами: 1" in w.cget("text") for w in controls)
        before = snapshot(source.parent)
        next(w for w in controls if w.cget("text") == "Подготовить для Miro Canvas").invoke()
        assert app.json_path.get() == str(source)
        assert app.target_dir.get() == ""
        vault = tmp_path / "Хранилище"
        (vault / ".obsidian").mkdir(parents=True)
        app.target_dir.insert(0, str(vault / "Доски"))
        with (
            patch.object(app, "_token", side_effect=AssertionError("unexpected auth")),
            patch("requests.Session.request", side_effect=AssertionError("unexpected HTTP")),
        ):
            run_desktop_worker(app)
        canvas, = vault.rglob("*.canvas")
        board = json.loads(canvas.read_text(encoding="utf-8"))
        assert not validate_board(board)
        assert board["miroCanvas"]["schemaVersion"] == 1
        assert board["miroSource"] == json.loads(source.read_text(encoding="utf-8"))
        assert snapshot(source.parent) == before
        app.guided.show(0)

        def verify(path, expected):
            app.guided.verify(path)
            timeout = app.after(5000, app.quit)

            def wait_for_verify():
                if app.guided.verify_button.cget("state") == "disabled":
                    app.after(30, wait_for_verify)
                else:
                    app.quit()

            app.after(20, wait_for_verify)
            app.mainloop()
            app.after_cancel(timeout)
            assert expected in app.guided.error.cget("text")

        verify(source, "Выгрузка проверена")
        verify(tmp_path / "sdk.json", "промежуточный файл")
        next(sidecar_path(source).glob("*.png")).write_bytes(b"corrupted")
        verify(source, "Проверка не пройдена")
    finally:
        app.destroy()


def snapshot(folder):
    return {f.relative_to(folder): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


def test_offline_example_in_the_illustrated_guide():
    source = Path(__file__).resolve().parents[1] / "docs" / "example" / "Demo.json"
    with patch("requests.Session.request", side_effect=AssertionError("unexpected network")):
        payload, state = application.inspect_existing_source(source)
    assert state["verified"] and len(state["assets"]["files"]) == 1
    assert len(payload["items"]) == 4 and len(payload["comments"]) == 1
    assert len(payload["comments"][0]["replies"]["data"]) == 2


@pytest.mark.parametrize("output_format", ["miro-canvas", "advanced-canvas", "native-canvas"])
def test_relocate_export_then_convert_offline(tmp_path, output_format):
    original = export_board(tmp_path / "export")
    before = snapshot(original.parent)
    moved = tmp_path / "Перенос" / original.name
    original.parent.rename(moved.parent)
    payload = json.loads(moved.read_text(encoding="utf-8"))
    assert payload["source_surface"] == "canonical"
    assert payload["completeness"]["capture_complete"] is True
    assert payload["completeness"]["board_complete"] is False
    assert payload["completeness"]["comments"]["thread_coverage"]["replies_verified"] is True
    assert payload["comments"][0]["replies"]["data"][-1]["text"] == "Next page answer"
    by_id = {i["id"]: i for i in payload["items"]}
    assert by_id["a"]["data"]["content"] == "REST"
    assert by_id["a"]["source_provenance"]["selected_field_sources"]["position.x"] == "web_sdk"
    assert by_id["a"]["source_provenance"]["original_items"]["web_sdk"]["content"] == "SDK"
    assert (sidecar_path(moved) / by_id["pic"]["local_name"]).read_bytes() == PNG
    vault = tmp_path / "vault"
    vault.mkdir()
    with patch("requests.Session.request", side_effect=AssertionError("offline conversion used HTTP")):
        result = application.run_existing_json_pipeline(
            source_json=moved, target_dir=vault / "Canvas", vault_root=vault, output_format=output_format,
        )
    assert snapshot(moved.parent) == before
    assert result.completeness["verified"]
    board = json.loads(result.canvas_path.read_text(encoding="utf-8"))
    assert not validate_board(board)
    if output_format != "native-canvas":
        assert board["miroSource"] == payload
    visible = "\n".join(node.get("text", "") for node in board["nodes"])
    assert "REST" in visible and "SDK only" in visible
    assert "First answer" in visible and "Next page answer" in visible
    assert "Miro source incomplete" not in visible
    assert [(vault / node["file"]).read_bytes() for node in board["nodes"] if node["type"] == "file"] == [PNG]


def test_optional_preview_keeps_link_and_does_not_block_conversion(tmp_path):
    source = export_board(tmp_path / "export", embed=True)
    result = application.run_existing_json_pipeline(
        source_json=source, target_dir=tmp_path / "Canvas", vault_root=tmp_path,
    )
    assert result.completeness["assets"]["requirements"]["optional_failed"] == 1
    board = json.loads(result.canvas_path.read_text(encoding="utf-8"))
    assert any(node.get("url") == "https://example.test/video" for node in board["nodes"])


def test_shared_attachments_never_consume_original_export(tmp_path):
    source = export_board(tmp_path / "export")
    sidecar = sidecar_path(source)
    before = snapshot(sidecar)
    for _ in range(2):
        result = application.run_existing_json_pipeline(
            source_json=source, target_dir=source.parent, vault_root=tmp_path, output_format="miro-canvas",
        )
        assert snapshot(sidecar) == before
        board = json.loads(result.canvas_path.read_text(encoding="utf-8"))
        assert any(node.get("file", "").startswith("Miro attachments/") for node in board["nodes"])


@pytest.mark.parametrize("failure", ["format", "sharing", "manifest", "canvas"])
def test_failed_reimport_preserves_previous_canvas_and_files(tmp_path, failure):
    source = export_board(tmp_path / "export")
    vault = tmp_path / "vault"
    target = vault / "Canvas"
    target.mkdir(parents=True)
    canvas = target / source.with_suffix(".canvas").name
    canvas.write_text("previous board", encoding="utf-8")
    old_sidecar = sidecar_path(canvas)
    old_sidecar.mkdir()
    (old_sidecar / "previous.png").write_bytes(b"previous")
    previous = snapshot(target)
    from Json_2_Canvas.publication import write_json_atomic

    def fail_write(path, data):
        if path.name == ("attachments.json" if failure == "manifest" else canvas.name):
            raise OSError("locked")
        write_json_atomic(path, data)

    faults = {
        "format": patch("miro2obsidian.application.apply_output_format", side_effect=OSError("locked")),
        "sharing": patch("Json_2_Canvas.attachment_store._copy_file_atomic", side_effect=OSError("locked")),
        "manifest": patch("Json_2_Canvas.attachment_store.write_json_atomic", side_effect=fail_write),
        "canvas": patch("Json_2_Canvas.attachment_store.write_json_atomic", side_effect=fail_write),
    }
    with faults[failure], pytest.raises(OSError, match="locked"):
        application.run_existing_json_pipeline(
            source_json=source, vault_root=vault, target_dir=target, output_format="miro-canvas",
        )
    assert snapshot(target) == previous
    assert not list(target.glob(".*backup-*"))
    assert application.inspect_existing_source(source)[1]["verified"]


def test_converting_another_export_does_not_consume_a_neighbouring_archive(tmp_path):
    first = export_board(tmp_path / "local")
    other = export_board(tmp_path / "remote")
    application.run_existing_json_pipeline(
        source_json=first, target_dir=first.parent, vault_root=tmp_path,
    )
    before = snapshot(first.parent)
    with pytest.raises(ValueError, match="another export"):
        application.run_existing_json_pipeline(
            source_json=other, target_dir=first.parent, vault_root=tmp_path,
        )
    assert snapshot(first.parent) == before


def test_preview_substitution_is_reported_in_the_portable_export(tmp_path):
    source = export_board(tmp_path / "export", preview_only=True)
    payload = json.loads(source.read_text(encoding="utf-8"))
    picture = next(item for item in payload["items"] if item["id"] == "pic")
    assert picture["asset_variant"] == "preview"
    assert picture["source_provenance"]["original_items"]["rest"]["asset_variant"] == "preview"
    assert payload["completeness"]["assets"]["requirements"]["image_previews"] == 1
    assert str(tmp_path) not in json.dumps(payload, ensure_ascii=False).replace("\\\\", "\\")
    assert payload["completeness"]["assets"]["files"] == {
        picture["local_name"]: {"size": len(PNG), "sha256": hashlib.sha256(PNG).hexdigest()},
    }


def test_standalone_merge_cannot_certify_a_changed_rest_attachment(tmp_path):
    source = tmp_path / "rest.json"
    output = tmp_path / "canonical.json"
    sidecar_path(source).mkdir()
    (sidecar_path(source) / "image.png").write_bytes(PNG[:-1] + b"!")
    data = rest_export([{"id": "p", "type": "image", "local_name": "image.png"}])
    data["completeness"]["assets"]["files"] = {
        "image.png": {"size": len(PNG), "sha256": hashlib.sha256(PNG).hexdigest()},
    }
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        finalize_merged_export(merge_sources(data, websdk_export([])), source_json=source, output_json=output)
    assert not output.exists()


def test_legacy_verified_json_still_checks_file_type_without_checksums(tmp_path, capsys):
    source = tmp_path / "old.json"
    data = rest_export([{"id": "p", "type": "image", "local_name": "image.png"}])
    source.write_text(json.dumps(data), encoding="utf-8-sig")
    sidecar_path(source).mkdir()
    picture = sidecar_path(source) / "image.png"
    picture.write_bytes(PNG)
    assert miro_pipeline.verify_export([str(source)]) == 0
    assert "checksums=unavailable" in capsys.readouterr().out
    picture.write_bytes(b"not an image")
    assert miro_pipeline.verify_export([str(source)]) == 1
    assert "signature" in capsys.readouterr().err


@pytest.mark.parametrize("damage", ["missing", "same_size", "missing_hash", "wrong_count"])
def test_verify_export_checks_disk_before_any_conversion(tmp_path, capsys, damage):
    source = export_board(tmp_path / "export")
    payload = json.loads(source.read_text(encoding="utf-8"))
    picture = next(sidecar_path(source).glob("*.png"))
    capsys.readouterr()

    def verify():
        with (
            patch.object(sys, "argv", ["miro2obsidian", "verify-export", str(source)]),
            patch.object(miro_pipeline, "resolve_token_from_args", side_effect=AssertionError("unexpected auth")),
        ):
            return miro_pipeline.main()

    assert verify() == 0
    assert "checksums=1" in capsys.readouterr().out
    if damage == "missing":
        picture.unlink()
    elif damage == "same_size":
        picture.write_bytes(PNG[:-1] + b"!")
    else:
        assets = payload["completeness"]["assets"]
        if damage == "missing_hash":
            assets["files"].clear()
        else:
            assets["requirements"]["images"] = 0
        source.write_text(json.dumps(payload), encoding="utf-8")
    assert verify() == 1
    assert "invalid" in capsys.readouterr().err
    with patch.object(sys, "argv", [
        "miro2obsidian", "--existing-json", "--source-json", str(source),
        "--vault-root", str(tmp_path), "--target-dir", str(tmp_path / "Canvas"),
    ]):
        assert miro_pipeline.main() == 1
    assert "Export failed" in capsys.readouterr().err
    with pytest.raises(ValueError, match="asset|file|checksum"):
        application.run_existing_json_pipeline(
            source_json=source, vault_root=tmp_path, target_dir=tmp_path / "Canvas",
        )
    assert not (tmp_path / "Canvas").exists()
    with pytest.raises(ValueError, match="asset|file|checksum"):
        agent_runner._verified_outcome(
            {"status": "complete", "artifact_path": str(source), "source_json": str(source)},
            board_url="https://miro.com/app/board/board-1/", output_format="raw-json",
            vault_root=tmp_path, target_dir=source.parent,
        )


def test_agent_cannot_claim_an_unrelated_json_as_the_verified_export(tmp_path):
    source = export_board(tmp_path / "export")
    other = source.with_name("unrelated.json")
    other.write_text('{"completeness":{"complete":true}}', encoding="utf-8")
    with pytest.raises(ValueError, match="canonical"):
        agent_runner._verified_outcome(
            {"status": "complete", "artifact_path": str(other), "source_json": str(source)},
            board_url="https://miro.com/app/board/board-1/", output_format="raw-json",
            vault_root=tmp_path, target_dir=source.parent,
        )


@pytest.mark.parametrize("damage", ["item", "comment", "counts", "selected", "coverage"])
def test_canonical_rejects_changes_not_supported_by_preserved_sources(tmp_path, damage):
    source = export_board(tmp_path / "export")
    payload = json.loads(source.read_text(encoding="utf-8"))
    if damage == "item":
        payload["items"][0]["data"]["content"] = "SDK"
    elif damage == "comment":
        payload["comments"][0]["replies"]["data"].pop()
    elif damage == "counts":
        payload["completeness"]["web_sdk"]["items"] = 0
        payload["provenance"]["counts"]["web_sdk_items"] = 0
    elif damage == "coverage":
        payload["completeness"]["comments"]["thread_coverage"]["resolved_threads_verified"] = True
    else:
        del payload["items"][0]["source_provenance"]["selected_field_sources"]
    with pytest.raises(ValueError):
        validate_canonical_export(payload)


@pytest.mark.parametrize("problem", ["same_file", "in_sidecar", "wrong_board", "selection"])
def test_invalid_sdk_capture_stops_before_rest_and_preserves_input(tmp_path, problem):
    output = tmp_path / "board.json"
    sdk = tmp_path / "sdk.json"
    sdk_data = websdk_export([])
    if problem == "same_file":
        sdk = output
    elif problem == "in_sidecar":
        sdk = sidecar_path(output) / "sdk.json"
        sdk.parent.mkdir()
    elif problem == "wrong_board":
        sdk_data["board"]["id"] = "different"
    else:
        sdk_data["export_scope"] = "selection"
    sdk.write_text(json.dumps(sdk_data), encoding="utf-8")
    before = snapshot(tmp_path)
    with (
        patch.object(application, "export_complete_board_source", side_effect=AssertionError("REST started")),
        pytest.raises(ValueError, match="Web SDK"),
    ):
        application.run_rest_experimental_pipeline(
            source_json=output, board_id="board-1", token="synthetic", websdk_json=sdk, output_format="raw-json",
        )
    assert snapshot(tmp_path) == before
