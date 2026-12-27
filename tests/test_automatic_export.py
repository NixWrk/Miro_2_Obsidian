"""Drive the real Web SDK app in a Chromium iframe. Only Miro is simulated."""

import base64
import gc
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

from miro2obsidian import application, websdk_capture
from scripts import miro_pipeline
from scripts.miro_export_bundle import sidecar_path
from tests.test_export_panel import BOARD
from tests.test_portable_export import PNG, export_board


def automatic_export(root: Path, desktop=None, *, mode="Miro URL", with_mcp=False) -> Path:
    playwright = pytest.importorskip("playwright.sync_api")
    root.mkdir(exist_ok=True, parents=True)
    opened, posted, downloads, errors = [], [], [], []
    real_capture = websdk_capture.capture_board

    def visit_board(url):
        opened.append(url)
        board_id = urlsplit(url).path.split("/")[-2]
        script = BOARD.replace("IMAGE_BYTES", base64.b64encode(PNG).decode()).replace("board-1", board_id)

        def intercept(route):
            target = route.request.url
            if target == url:
                route.fulfill(content_type="text/html", body=f'<iframe src="{server.app_url}"></iframe>')
            elif target == "https://miro.com/app/static/sdk/v2/miro.js":
                route.fulfill(content_type="text/javascript", body=script)
            elif urlsplit(target).netloc == f"localhost:{server.port}":
                if route.request.method == "POST":
                    posted.append(urlsplit(target).path)
                route.continue_()
            else:
                route.abort()

        trace = []
        page = browser.new_page(service_workers="block", accept_downloads=False)
        try:
            # Model the user approving the browser's local-network prompt on this
            # isolated, intercepted page. Nothing is changed in a user's profile.
            page.context.grant_permissions(["local-network-access"], origin="https://miro.com")
            page.route("**/*", intercept)
            page.on("response", lambda r: trace.append((r.status, urlsplit(r.url).path)))
            page.on("requestfailed", lambda r: trace.append((r.failure, urlsplit(r.url).path)))
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("download", lambda _: downloads.append(True))
            with page.expect_response(
                lambda r: r.request.method == "POST" and urlsplit(r.url).path == "/api/captures", timeout=12000,
            ) as response:
                page.goto(url, wait_until="domcontentloaded", timeout=10000)
            assert response.value.status == 200 and not response.value.finished()
        except Exception:
            errors.append((board_id, trace))
            raise
        finally:
            page.close()
        return True

    def open_board(url):
        try:
            return runner.submit(visit_board, url).result()
        except Exception as exc:
            errors.append(str(exc))
            raise

    def capture(board_id, **kwargs):
        kwargs["timeout_seconds"] = 2  # A failed simulated board must not stall CI.
        return real_capture(board_id, port=server.port, capture_dir=server.capture_dir, **kwargs)

    with (
        ThreadPoolExecutor(max_workers=1) as runner,
        ExitStack() as cleanup,
        websdk_capture.CaptureServer(port=0, capture_dir=root / "cache") as server,
        patch.object(websdk_capture, "capture_board", capture),
        patch.object(websdk_capture.webbrowser, "open", open_board),
    ):
        # Reuse Chromium for a list, like a user's default browser. Keep all
        # Playwright calls on one thread and close every context after its POST.
        pw = runner.submit(lambda: playwright.sync_playwright().start()).result()
        cleanup.callback(lambda: runner.submit(pw.stop).result())
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Install Playwright Chromium to exercise the local Miro app")
        browser = runner.submit(pw.chromium.launch).result()
        cleanup.callback(lambda: runner.submit(browser.close).result())
        folder = root / "export"
        try:
            source = export_board(folder, desktop=desktop, mode=mode, automatic=True,
                                  stored=desktop is None, with_mcp=with_mcp)
        finally:
            assert not errors, errors
    ids = ["board-1", "board-2"] if mode == "Miro URL list" else ["board-1"]
    assert opened == [f"https://miro.com/app/board/{bid}/" for bid in ids]
    assert posted == ["/api/captures"] * len(ids)
    assert not errors and not downloads and not (root / "sdk.json").exists()
    assert len(list(folder.rglob("*.json"))) == len(ids)
    for path in folder.rglob("*.json"):
        data, check = application.inspect_existing_source(path)
        assert check["verified"] and data["source_surface"] == "canonical"
        assert {obj["id"] for obj in data["items"]} == {"a", "pic", "b", data["board"]["id"]}
        picture = next(obj for obj in data["items"] if obj["id"] == "pic")
        assert picture["asset_variant"] == "web_sdk_original"
        assert (sidecar_path(path) / picture["local_name"]).read_bytes() == PNG
        if data["board"]["id"] == "board-1":
            assert len(data["comments"]) == 1
            assert b"Next page answer" in path.read_bytes()
        assert miro_pipeline.verify_export([str(path)]) == 0
    return source


def test_link_to_folder_without_download(tmp_path):
    automatic_export(tmp_path)


@pytest.mark.skipif(os.name != "nt", reason="Native GUI requires a Windows display")
@pytest.mark.parametrize("mode", ["Miro URL", "Miro URL list"])
def test_desktop_automatic(tmp_path, monkeypatch, mode):
    import Miro_2_Obsidian_GUI as gui

    monkeypatch.setenv("MIRO2OBSIDIAN_UI_SETTINGS", str(tmp_path / "ui.json"))
    monkeypatch.setattr(gui, "show_error_later", lambda *_: None)
    monkeypatch.setattr(gui, "load_access_token", lambda: "synthetic")
    monkeypatch.setattr(gui, "save_access_token", lambda *_: pytest.fail("unexpected write"))
    # Retire prior Tcl objects on the Tk thread, before worker threads start.
    gc.collect()
    app = gui.MiroPipelineApp()
    app.withdraw()
    try:
        app.workflow_mode.set("Code automation")
        app.guided.workflow_changed("Code automation")
        automatic_export(tmp_path, app, mode=mode)
    finally:
        app.destroy()


def test_timeout_leaves_existing_folder_untouched(tmp_path):
    previous = application.folder_source_path(tmp_path, "board-1")
    previous.parent.mkdir()
    previous.write_bytes(b"previous")
    with (
        patch("miro2obsidian.websdk_capture.capture_board", side_effect=websdk_capture.CaptureTimeout("No board")) as receive,
        patch("miro2obsidian.application.export_complete_board_source") as rest,
        patch.object(miro_pipeline, "load_access_token", return_value="synthetic"),
        patch.object(sys, "argv", ["miro2obsidian", "--board-url", "https://miro.com/app/board/board-1/",
                                   "--export-folder", str(tmp_path), "--websdk-auto", "--websdk-no-open",
                                   "--websdk-timeout", "10", "--stored-token"]),
    ):
        assert miro_pipeline.main() == 1
    assert receive.call_args.kwargs["timeout_seconds"] == 10
    assert receive.call_args.kwargs["open_board"] is False
    rest.assert_not_called()
    assert previous.read_bytes() == b"previous"


def test_link_normalization():
    assert application.board_id_from_reference("https://miro.com/app/board/X%3D/?focus=abc#foo") == "X="
    for invalid in ("https://miro.com.evil.test/app/board/A/", "X%2F..", "http://miro.com/app/board/A/"):
        with pytest.raises(ValueError):
            application.board_id_from_reference(invalid)
