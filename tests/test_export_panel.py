"""Use the real local UI and pipeline with a fully offline board API."""

import base64
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from miro2obsidian.application import inspect_existing_source
from miro2obsidian.websdk_server import running_websdk_server
from scripts.miro_export_bundle import sidecar_path
from tests.test_portable_export import PNG, export_board


BOARD = """
const image = Object.assign(Object.create({
    async getDataUrl(format) {
        if (format !== "original") throw new Error("unexpected preview");
        return "data:image/png;base64,IMAGE_BYTES";
    }
}), {id: "pic", type: "image", width: 125, height: 70, x: 0, y: 200});
const items = [image, {id: "b", type: "sticky_note", content: "Demo", x: 2, y: 2}];
window.miro = {board: {
    ui: {on: async () => {}},
    get: async () => items,
    getSelection: async () => items.slice(1),
    getInfo: async () => ({id: "board-1", name: "Demo"}),
    getMetadata: async () => ({}), getLayerIndex: async () => 1,
    getAppData: async () => ({}), experimental: {get: async () => []},
}};
"""


def exercise_panel(tmp_path, *, screenshots=None):
    playwright = pytest.importorskip("playwright.sync_api")
    with running_websdk_server(port=0) as port, playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Install Playwright Chromium to exercise the local panel")
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 780}, service_workers="block")
        page.set_default_timeout(6000)

        def intercept(route):
            url = route.request.url
            if url == "https://miro.com/app/static/sdk/v2/miro.js":
                route.fulfill(content_type="text/javascript", body=BOARD.replace(
                    "IMAGE_BYTES", base64.b64encode(PNG).decode()))
            elif urlsplit(url).netloc == f"localhost:{port}":
                route.continue_()
            else:
                route.abort()

        page.route("**/*", intercept)
        page.goto(f"http://localhost:{port}/panel.html")
        for language in ("ru", "en"):
            page.locator(f'[data-language="{language}"]').click()
            page.locator("#include-originals").check()
            page.locator("#export-board").click()
            download = page.locator("#download-json")
            page.wait_for_selector("#download-json:enabled")
            assert download.inner_text() == ("Скачать JSON" if language == "ru" else "Download JSON")
            assert ("Данные готовы" if language == "ru" else "Ready.") in page.locator("#export-status").inner_text()
            assert ("оригиналы" if language == "ru" else "original") in page.locator(".originals").inner_text()
            assert download.bounding_box()["y"] < 720
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            if screenshots:
                page.screenshot(path=screenshots / f"panel-{language}.png", full_page=True)
            with page.expect_download() as downloaded:
                download.click()
            capture = tmp_path / f"panel-{language}.json"
            downloaded.value.save_as(capture)
            assert json.loads(capture.read_bytes())["export_scope"] == "board"
            output = export_board(tmp_path / language, panel_capture=capture)
            data, status = inspect_existing_source(output)
            assert status["verified"]
            picture = next(item for item in data["items"] if item["id"] == "pic")
            assert picture["asset_variant"] == "web_sdk_original"
            assert (sidecar_path(output) / picture["local_name"]).read_bytes() == PNG
        page.locator("summary", has_text="Export selection").click()
        page.locator("#export-selection").click()
        assert "Selection only" in page.locator("#export-status").inner_text()
        browser.close()


def test_whole_board_panel_download_into_portable_folder(tmp_path):
    exercise_panel(tmp_path)


def test_offline_guide_languages_and_illustrations():
    playwright = pytest.importorskip("playwright.sync_api")
    uri = (Path(__file__).resolve().parents[1] / "docs" / "start.html").as_uri()
    with playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Install Playwright Chromium to exercise the illustrated guide")
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.route("https://**/*", lambda route: route.abort())
        page.goto(uri)
        for language, width in (("en", 1280), ("ru", 360)):
            page.set_viewport_size({"width": width, "height": 740})
            page.locator(f'nav a[href="#{language}"]').click()
            main = page.locator("main:visible")
            assert main.get_attribute("lang") == language
            assert main.locator("img").count() == 12
            assert main.evaluate("""async root => {
                for (const img of root.querySelectorAll("img")) {
                    img.loading = 'eager';
                    await img.decode();
                    if (img.naturalWidth < 320 || img.src !== img.closest("a").href) return false;
                }
                return document.body.scrollWidth <= innerWidth;
            }""")
        browser.close()
