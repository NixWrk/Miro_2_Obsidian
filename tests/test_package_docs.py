import re
from urllib.parse import urlsplit

from miro2obsidian.application import inspect_existing_source
from release.package_docs import stage


def test_portable_package_has_working_local_guides_and_verified_example(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", "example-revision")
    destination = tmp_path / "Miro Full Exporter"
    stage(destination, windows=True)
    assert (destination / "START-HERE.txt").is_file()
    assert len(list((destination / "docs" / "guide").glob("*.png"))) == 24
    _, check = inspect_existing_source(destination / "docs" / "example" / "Demo.json")
    assert check["verified"]
    for path in destination.rglob("*"):
        if path.suffix not in {".md", ".html"}:
            continue
        contents = path.read_text(encoding="utf-8")
        for raw in re.findall(r'\]\(([^)\s]+)\)|(?:src|href)="([^"]+)"', contents):
            part = urlsplit(raw[0] or raw[1])
            if not part.scheme and part.path:
                target = (path.parent / part.path).resolve()
                assert target.is_relative_to(destination) and target.is_file(), (path, target)
    assert "/blob/example-revision/" in (destination / "README.md").read_text(encoding="utf-8")
