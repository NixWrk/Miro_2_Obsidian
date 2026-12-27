"""Stage the end-user documentation without copying local work or private captures."""

import argparse
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = (
    "README.md", "README.ru.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "ROADMAP.md",
    "docs/start.html", "docs/MIRO_APP_SETUP.md", "docs/MIRO_APP_SETUP.ru.md",
    "docs/WORKFLOW_MODES.md", "docs/WORKFLOW_MODES.ru.md", "docs/MIRO_CAPABILITIES.md",
    "docs/EXPORT_PATHS.ru.md", "docs/EXPORT_ACCEPTANCE.ru.md", "tools/miro_websdk_exporter/README.md",
    "docs/example/Demo.json", "docs/example/Demo_files/rest_Доска 1_image.png",
)


def stage(destination: Path, *, windows: bool):
    files = set(DOCUMENTS)
    guide = (ROOT / "docs/start.html").read_text(encoding="utf-8")
    files.update("docs/" + path for path in re.findall(r'<img src="(guide/[\w-]+\.png)"', guide))
    revision = os.environ.get("GITHUB_SHA") or "HEAD"
    for name in sorted(files):
        source = ROOT / name
        target = destination / name
        target.parent.mkdir(exist_ok=True, parents=True)
        if source.suffix != ".md":
            shutil.copyfile(source, target)
            continue

        def link(match):
            # Keep all included guides offline. Developer references outside
            # the distribution open at the source revision of a CI release.
            raw = match.group(1)
            parts = urlsplit(raw)
            if parts.scheme or not parts.path or parts.netloc:
                return match.group(0)
            local = (source.parent / parts.path).resolve().relative_to(ROOT).as_posix()
            if local in files:
                return match.group(0)
            fragment = "#" + parts.fragment if parts.fragment else ""
            return f"](https://github.com/NixWrk/Miro_2_Obsidian/blob/{revision}/{local}{fragment})"

        markdown = re.sub(r"\]\(([^)\s]+)\)", link, source.read_text(encoding="utf-8"))
        target.write_text(markdown, encoding="utf-8")
    if windows:
        shutil.copyfile(ROOT / "release/START-HERE.txt", destination / "START-HERE.txt")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("--platform", required=True, choices=["windows", "linux", "macos"])
    args = parser.parse_args()
    stage(args.destination, windows=args.platform == "windows")
