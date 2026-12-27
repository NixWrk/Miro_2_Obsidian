# Miro Full Exporter

**English** | [Russian](README.ru.md)

**First run on Windows** · Extract the ZIP, open `miro2obsidian-gui.exe` and
choose **Illustrated guide**. You can also open [docs/start.html](docs/start.html#en)
in your browser from the extracted folder. See the [API coverage matrix](docs/MIRO_CAPABILITIES.md)
for supported sources and known limits.

A local-first application for saving available Miro board data on your computer.
Save portable JSON, comments, attachments and
source provenance to any folder, and optionally convert that export to Obsidian Canvas.

The supported production path combines a strict Miro REST export, REST
comments, downloaded assets, and a fresh whole-board Web SDK export. It keeps
the original source objects and field-level provenance in the canonical JSON
as a reusable export. Canvas conversion is an optional next step.

The repository, package, commands (`miro2obsidian`, `miro2obsidian-gui`) and
downloaded executable names retain their existing names for compatibility.

> Coverage follows the implemented API sources, not a byte-for-byte Miro backup. Known
> API limitations are recorded in the output instead of being hidden.

## What it does

- Exports all paginated board items available through Miro REST.
- Exports available REST comments and metadata, checks returned reply counts and follows server-provided reply links; reports unverified thread coverage.
- Captures the whole open board through the Miro Web SDK `maximum_board_v1`
  profile.
- Merges REST and Web SDK data without discarding either original source.
- Downloads required image, document, and `doc_format` assets.
- Converts text, shapes, sticky notes, files, links, frames, groups, connectors,
  comments, mind maps, code blocks, and supported slide data to JSON Canvas.
- Validates completeness, IDs, file references, edges, item mapping, geometry,
  and visual regression fixtures.
- Supports both a reproducible CLI pipeline and a desktop GUI.

The desktop guides you through four steps: workflow, source, destination, and
export progress. **Export data** is the default and accepts any output folder.
**For Obsidian** offers Miro Canvas (recommended), standard Canvas and Advanced
Canvas. Existing JSON selects the Obsidian conversion path automatically.
Additional board data, connection options, and conversion settings are collapsed.

## Status

The conversion pipeline is working and covered by an automated regression
suite. It is currently a Windows-focused pre-release tested with Python 3.13.

The known historical Miro OAuth credential has been revoked and is absent from
the release tree. See [`SECURITY.md`](SECURITY.md) for the current handling policy.

This project does not synchronize changes back to Miro. The
[miro-canvas](https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas) Obsidian plugin, which draws the Miro look from boards
written in the `miro-canvas` format, lives in its own repository.

This build includes automatic Web SDK transfer from the development branch,
with the current collector and merge checks. Tests use an offline Miro board
simulation. Live acceptance is pending. Token renewal and a local MCP service
are separate features outside this integration. See the [roadmap](ROADMAP.md).

## Data flow

```text
Miro board
  -> strict REST item pagination + REST comments
  +  fresh whole-board Web SDK export
  -> canonical REST/Web SDK union with provenance
  +  optional Miro MCP evidence and files
  -> required local assets
  -> portable export JSON + attachment sidecar
  -> optional Json_2_Canvas/Converter.py
  -> validated Obsidian .canvas
```

REST remains authoritative for shared item IDs. Web SDK data fills empty fields
and contributes Web SDK-only items. Every original source item remains under
`source_provenance.original_items`.

## Requirements

- Windows 10 or 11 for the currently tested GUI and visual workflow.
- Python 3.13.
- Node.js only for the three optional Web SDK JavaScript smoke tests.
- Obsidian only for Canvas use and final visual verification.
- A user-owned Miro Developer App for direct Miro exports.

Converting an existing canonical JSON file does not require Miro credentials or
network access.

## Installation

### Ready-made builds

The Build workflow targets Windows, macOS and Linux with two programs: the
desktop window (`miro2obsidian-gui`, on macOS `Miro 2 Obsidian.app`) and the
command line (`miro2obsidian`). Check the assets of the selected
[release](https://github.com/NixWrk/Miro_2_Obsidian/releases) for an available
build for your platform. A packaged build needs no separately installed Python;
unpack its archive and run one program. Cross-platform and clean-machine
acceptance remain on the [roadmap](ROADMAP.md).

The builds are not code-signed yet. On Windows, SmartScreen may warn on first
start: choose **More info → Run anyway**. On macOS, open the app with a
right-click → **Open** the first time. `--self-test` checks that a build found
everything it ships with.

### From source

Runtime:

```powershell
python -m pip install .
```

Development, tests, and visual regression:

```powershell
python -m pip install -e .
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
```

Build the programs yourself with `python -m PyInstaller release/miro2obsidian.spec`
(results in `dist/`); the Build workflow does the same on Windows, macOS and
Linux and publishes them when a `v<version>` tag is pushed.

### Coding agents

Repository-aware coding agents should start with [`AGENTS.md`](AGENTS.md).
Codex users can optionally install the repeatable repository skill:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_agent_skill.ps1
```

Invoke it as `$maintain-miro-2-obsidian`. The skill covers setup, architecture
rules, testing, packaging, and publishing recipes. No MCP server is required for
local repository maintenance.

Agents that read, check or edit the boards themselves - not the repository -
get a second skill that describes the board format and validates boards
against the versioned schema (`python -m miro2obsidian.validate`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_agent_skill.ps1 -Name miro-canvas-format
```

A third skill, `miro2obsidian-import`, lets an agent walk a person through the
whole import - getting the program, creating their own Miro app, exporting,
converting to the format they use and checking the result - without ever
handling their credentials:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_agent_skill.ps1 -Name miro2obsidian-import
```

Add `-Agent claude` to install any of the skills for Claude Code instead of
Codex. Ready-made builds check boards with `miro2obsidian validate <file>`.

## Quick start

New to Miro Developer Apps? Start with [Connect your own Miro boards](docs/MIRO_APP_SETUP.md).
The one-time setup normally takes 10-20 minutes. In the packaged desktop app
you can start the local Web SDK server without a terminal. You still need to
configure your Miro app and download the whole-board JSON from the board.

### Convert an existing JSON export

```powershell
miro2obsidian `
  --existing-json `
  --source-json path\to\board.json `
  --vault-root path\to\ObsidianVault `
  --target-dir path\to\ObsidianVault\CanvasFolder
```

### Export data without Obsidian

### Export directly from a link

Choose **Code automation** before connecting if you want to reuse access.
Select **Miro URL**, paste the link, keep **REST + Web SDK → Automatically**,
choose **Export data** and select a folder. The program opens the board in
your browser. If asked, sign in and allow local network access for miro.com.
If nothing happens after 20 seconds, open **More apps** on the board and
choose your installed app. Keep the board open. You need no separate download.
For a list the desktop repeats this for each board.

```powershell
miro2obsidian --board-url "https://miro.com/app/board/BOARD_ID/" --export-folder "D:\Miro" --websdk-auto --stored-token
```

Replace the example link. The command uses an existing saved connection.
Use `--oauth` with a configured app for interactive authorization.
The result goes in `_miro_sources`. Move the whole folder, including its files.
The app waits 300 seconds per board. Use `--websdk-timeout 900` for a large
board (maximum 1800) or `--websdk-no-open` if the app is already running on
the correct board. A timeout stops the export. For manual transfer choose
**From file…** or replace `--websdk-auto` with `--websdk-json path\board.json`.
See [the workflow guide](docs/WORKFLOW_MODES.md) for storage details.

### Read Miro MCP data

On the Source screen select **Miro URL**, paste the link and choose an export method.

* **REST + Web SDK + MCP** adds independent observations to the normal export.
  Use automatic transfer or a downloaded Web SDK file.
* **MCP only (snapshot)** works with a link and a separate Miro sign-in.
  Click Continue on the first screen, choose the method and export to a folder.
  This snapshot is for cross-checking. Canvas still requires REST and Web SDK.

Choose the board team in the browser. The app keeps the separate MCP sign-in
in memory for this run. Check access roles, comments and images before sharing
your export. The usual REST + Web SDK flow still works without MCP.

To save a standalone snapshot, substitute your board link in this example.

```powershell
miro2obsidian mcp-export --board-url "https://miro.com/app/board/BOARD_ID/" --export-folder "D:\Miro"
```

To combine all three sources using an existing saved REST connection, run

```powershell
miro2obsidian --board-url "https://miro.com/app/board/BOARD_ID/" --export-folder "D:\Miro" --websdk-auto --stored-token --miro-mcp
```

Keep each JSON and matching `_files` folder together in `_miro_sources`.
Use `miro2obsidian verify-mcp "path\name.miro-mcp.json"` for a snapshot and
`verify-export` for the combined export. The client allows up to 40 MCP tool
calls per board by default. Change it with `--mcp-call-limit 10`.
See [coverage and limitations](docs/MIRO_CAPABILITIES.md) for details.

### Export using a downloaded file

Choose **From file…** for a single board. No Obsidian vault or plugin is required.

```powershell
miro2obsidian `
  --stored-token `
  --board-id <board_id> `
  --websdk-json path\to\websdk-board.json `
  --source-json path\to\Exports\board.json `
  --format raw-json
```

This example uses a token previously saved through GUI Code automation.
For a first connection use the setup guide and `--oauth` instead. A fresh
whole-board Web SDK capture is required for maximum public-API coverage; without
it you must explicitly choose `--rest-only`. Keep `board.json` and `board_files/` together.
`--target-dir` and `--vault-root` are required only for Canvas formats.

The result screen opens the saved folder and offers **Prepare for Miro Canvas**.
That action selects the saved JSON for offline conversion and asks for an
Obsidian destination; it does not contact Miro or start conversion automatically.
**Learn about Miro Canvas** opens the independent plugin's repository.

### Move and check a saved export

The desktop saves boards under `_miro_sources` in the folder you choose.
**Open folder** takes you there. The CLI writes to `--source-json`. Copy the
JSON and its matching `<name>_files` folder together. Keep the matching names
and relative paths. For example, copy both `board.json` and `board_files`.
You can keep the downloaded Web SDK capture separately.

Repeating an export to the same path replaces the JSON and its entire
attachment folder. Keep personal notes and unrelated files outside that
folder. Use a new destination to retain previous versions.

Run this check on the **destination** before removing an older copy.

```powershell
miro2obsidian verify-export "D:\Exports\board.json"
```

The check works offline without a vault. Exit code 0 means the declared
sources, counts, provenance and local files passed. Exit code 1 means the
export could not be verified. For a missing or changed file, restore the pair
from the original folder. New exports record relative paths, sizes and SHA-256
in `completeness.assets.files`. Earlier exports can pass structural and file
checks with `checksums=unavailable`. Checksums detect changes since export
and do not authenticate the JSON itself.

Read `source=canonical` as REST + Web SDK and `source=rest` as REST only.
`image_previews` counts image downloads that used the preview fallback.
`optional_failed` counts unavailable embed thumbnails. The converter keeps
a usable embed URL as a link. Even on a successful combined capture,
`board_complete` stays false because the public APIs have coverage limits.
The Canvas keeps this evidence in `miroSource` for formats that support it.
Use **Existing JSON** to convert the moved export later. The source folder
remains reusable even if you save the Canvas beside the JSON.

### Use the desktop GUI

The desktop window, its dialogs, local setup page and Web SDK exporter share
the Miro Full Exporter identity and visual theme. Use **Language → EN / RU** and **Appearance →
Light / Dark** in the desktop sidebar; open dialogs include the same controls.
Browser pages offer **EN / RU** and **Obsidian dark theme**. Changing these
preferences preserves form values and is independent of the exported Canvas
theme. Desktop preferences are saved in `miro2obsidian/ui_preferences.json`
under the OS application-data folder; browser preferences are per browser and
host. See the [design system](docs/DESIGN_SYSTEM.md).

```powershell
miro2obsidian-gui
```

The GUI has four source choices and three execution modes:

- **Manual**: operate Miro yourself and optionally select a downloaded
  whole-board JSON in **Whole-board Web SDK JSON (required)** for strict REST/Web SDK union.
  Expand **Export method and coverage** for inline download steps and copy buttons.
- **Code automation**: code runs REST, comments, assets, and Canvas conversion
  with narrated log steps. The token is kept in the OS credential store when available;
  the CLI can repeat exports with `--stored-token` without a browser.
- **Agent**: a local agent using the JSON-stdio adapter attempts browser steps
  and Web SDK capture too. The GUI opens a dedicated Chromium profile and
  passes its temporary local CDP endpoint to any adapter. A locally installed
  Codex CLI is an optional default.
  Sign-in, MFA, and team approval can still require the account owner.

See [three workflow modes](docs/WORKFLOW_MODES.md) for setup and limits.

Choose **Automatically** for URL lists or explicitly choose **REST only
(less data)**. The CLI accepts one of `--websdk-auto`, `--websdk-json` and
`--rest-only` for live boards. Offline conversion needs none of these.

| Source method | What the current exporter saves | Main limits |
|---|---|---|
| REST only | Available text, sticky notes, shapes, frames, cards, connectors, images, documents and embeds; connector/group details, group members, tag assignments and board metadata; experimental mindmaps when enabled; available comments and attachments | All-resolved-thread coverage is unverified; assets can be previews or generated PDF/HTML |
| Web SDK capture | Supported board objects, groups/tags, experimental shapes/mindmaps, layer indices and exporting-app metadata; may fill values absent from REST | Unavailable methods are recorded; metadata of other apps is inaccessible; comments/files come from the REST/download path |
| REST + Web SDK (default) | Union of both sources, preserving original records and field provenance; REST takes priority for shared values | API restrictions remain; unsupported widgets can expose geometry without their content |

The [independent coverage audit and implementation follow-up](docs/MIRO_EXPORT_AUDIT_2026-10-06.md) records the fixed tag-pagination defect, added reads and remaining live verification work. The JSON stores captured source evidence. Canvas can display only what its
format and converter support, so JSON coverage and visible Canvas coverage are
different. Neither method promises every Miro detail. The source page shows
this comparison alongside the Web SDK instructions.

The GUI supports four source choices:

- **Miro account**: use **Set up Miro app** for session-only credentials,
  authenticate, list visible boards, and choose one. **Code automation** stores
  only the token in the OS credential store.
- **Miro URL**: export one board URL.
- **Miro URL list**: export board URLs from a Markdown or JSON file.
- **Existing JSON**: convert a local canonical JSON without contacting Miro.

### Choose an output format

The local shared-schema draft also validates the plugin's editable contours,
image appearance, exact group membership, native mindmap tree and native card
corner policy. These additive fields keep schemaVersion 1 and never change
miroSource. Schema publication and the plugin pin refresh remain pending;
converter output commands are unchanged. [Draft contract](docs/NATIVE_EDITING_SCHEMA.md).

The CLI retains its existing `advanced-canvas` default. The GUI starts with
**Export data** (`raw-json`); **For Obsidian** starts with `miro-canvas` and
shows the three Canvas formats. Plugin installation is opt-in for Advanced Canvas.
All four formats remain available through `--format`:

- `advanced-canvas` (default): today's Canvas for the [Advanced Canvas](https://github.com/Developer-Mike/obsidian-advanced-canvas)
  plugin, with the richest styling.
- `native-canvas`: plain [JSON Canvas 1.0](https://jsoncanvas.org/spec/1.0/),
  no plugin required. Text becomes Markdown; no HTML is left in the file.
- `miro-canvas`: for the [`miro-canvas`](https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas) Obsidian plugin,
  which draws the Miro look (fonts, colors, shapes, frames) from the
  preserved source data.
- `raw-json`: writes no Canvas at all, only the canonical Miro export JSON.
  Only meaningful when exporting from Miro; `--existing-json` already has
  that JSON as its input and rejects this format with a clear error.

```powershell
miro2obsidian `
  --existing-json `
  --source-json path\to\board.json `
  --vault-root path\to\ObsidianVault `
  --target-dir path\to\ObsidianVault\CanvasFolder `
  --format native-canvas
```

### Shared attachments

By default, once a board's Canvas is written, identical attachments (the
same image or file, byte for byte) are folded into one shared copy instead
of staying in that board's own `<board>_files` sidecar folder. Two boards
with the same picture, or a board imported twice, end up pointing at the
same file rather than each keeping their own copy.

Shared files live in `Miro attachments/` next to the vault's configured
attachment folder (or at the vault root if there is none), named
`<original name>-<content hash><extension>`. A manifest at
`.miro2obsidian/attachments.json` tracks which content hash maps to which
file; it is rebuilt as needed if a shared file is edited or removed by hand.
An exported `.html` document stays in its own sidecar, since it may
reference files beside it by name.

Pass `--keep-board-attachments` (CLI) or clear "Store identical attachments
once" (GUI) to keep today's per-board sidecar layout instead.

### Export maximum public-API data

The [beginner setup guide](docs/MIRO_APP_SETUP.md) explains every Miro screen,
the difficulty and benefit, team installation, troubleshooting, and which steps
the future first-run wizard will automate.

1. Create an app in a Developer team and install it in the team that owns the board.
2. Register `http://localhost:8765/callback` as an OAuth redirect URI.
3. Enable `boards:read` and `team:read`. Add `boards:write` only for probe
   scripts that intentionally create test items.
4. Use **Set up Miro app** in the desktop app. The following environment
   variables are only needed for command-line OAuth.

```powershell
$env:MIRO_CLIENT_ID = "<your app client id>"
$env:MIRO_CLIENT_SECRET = "<your app client secret>"
$env:MIRO_REDIRECT_URI = "http://localhost:8765/callback"
```

5. In **Export method and coverage**, click **Start Web SDK server** and
   keep the desktop window open. The terminal command for the same server is

```powershell
miro2obsidian websdk-serve --port 8766
```

6. Register `http://localhost:8766/index.html` as the Miro App URL, install the
   app into the target board's team, open it on that board, and choose
   **Export board**. Wait for readiness and click **Download JSON**. To capture
   original images in the SDK file, tick the checkbox before exporting.
7. Run the transactional production pipeline with the downloaded Web SDK JSON:

```powershell
miro2obsidian `
  --oauth `
  --board-id <board_id> `
  --websdk-json path\to\websdk-board.json `
  --source-json path\to\canonical-board.json `
  --vault-root path\to\ObsidianVault `
  --target-dir path\to\ObsidianVault\CanvasFolder
```

By default, the REST and Web SDK captures must describe the same board, be no
more than 24 hours old, and be no more than 60 minutes apart. The run fails
before publication if pagination, comments, required assets, source identity,
or Canvas integrity is incomplete.

For unattended Windows REST exports after one GUI connection, use
`--stored-token` under the same Windows account. The GUI's **Forget saved token**
button removes that connection.

## Source completeness

A successful maximum export requires:

- complete REST item pagination;
- all pages of available REST comment collections, with reply counts and supplied continuation links checked;
- a fresh `maximum_board_v1` Web SDK board capture;
- matching board identity across both sources;
- zero missing required assets;
- `completeness.complete: true` and `capture_complete: true`;
- a parseable Canvas with unique node IDs and valid file and edge references.

`board_complete` remains `false` by design because Miro's public APIs do not
promise access to hidden internals of unsupported widgets. In particular, the
Web SDK cannot replace REST comments, and some table, document, slide, and
unsupported-widget details may not be available from either public surface.
Comment `complete` means the available collection pages were captured, not proof
of every thread on Miro. `completeness.comments.thread_coverage` records reply
verification and explicitly leaves all-resolved-thread coverage unverified.

See the measured [Miro versus Canvas display gaps](docs/MIRO_VS_CANVAS_DISPLAY_GAPS.md)
and the [Miro capability matrix](docs/MIRO_CAPABILITIES.md).

## Validation

Run the full regression loop:

```powershell
python -m scripts.run_regression
```

Run the faster structural suite without browser screenshots:

```powershell
python -m scripts.run_regression --skip-render
```

Individual checks:

Pytest discovers the repository's `tests/` directory by default. Local worktrees,
archives, and exported boards under ignored `work/` are not part of this suite.

```powershell
python -m compileall -q Json_2_Canvas Miro_2_Json miro2obsidian scripts tools tests Miro_2_Obsidian_GUI.py
python -m ruff check Json_2_Canvas Miro_2_Json miro2obsidian scripts tools tests Miro_2_Obsidian_GUI.py
python -m pytest -q
node tests\websdk_serialization_smoke.js tools\miro_websdk_exporter\exporter.js
node tests\websdk_capture_completeness_smoke.js tools\miro_websdk_exporter\exporter.js
node tests\websdk_handoff_smoke.js tools\miro_websdk_exporter\exporter.js
```

The browser renderer is a fast diagnostic harness. Real Obsidian remains the
visual source of truth: open the converted board in a vault.

## Repository layout

| Path | Purpose |
|---|---|
| `Json_2_Canvas/` | Converter core, scale engine, and focused JSON-to-Canvas GUI |
| `Miro_2_Json/` | REST downloader helpers and legacy focused downloader GUI |
| `scripts/` | OAuth, export, merge, pipeline, probes, audits, and regression commands |
| `tests/` | Unit tests and minimized regression fixtures |
| `tools/miro_websdk_exporter/` | Buildless whole-board Web SDK exporter |
| `tools/canvas_render/` | Fast diagnostic Canvas renderer |
| `tools/obsidian_plugins/` | Small local plugins used by the validation workflow |
| `docs/` | Setup, capability evidence, runbooks, product plans, and display limitations |
| `ROADMAP.md` | Remaining public-release, onboarding and conversion work |

Local boards, exports, vaults, credentials, browser output, and caches are
excluded by `.gitignore`.

## Documentation

- [Documentation index](docs/README.md)
- [Beginner Miro app setup](docs/MIRO_APP_SETUP.md)
- [Web SDK exporter](tools/miro_websdk_exporter/README.md)
- [Miro versus Canvas display gaps](docs/MIRO_VS_CANVAS_DISPLAY_GAPS.md)
- [Miro API and item capability matrix](docs/MIRO_CAPABILITIES.md)
- [Source-expansion runbook](docs/SOURCE_EXPANSION.md)
- [`miro-canvas` Obsidian plugin](https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas)
- [Roadmap](ROADMAP.md)
- [Fixture format](tests/fixtures/README.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## Security

Never commit OAuth client secrets, access tokens, authorization callback URLs
containing `code=...`, real private board exports, or local `.env` files. See
[`SECURITY.md`](SECURITY.md) before reporting a vulnerability or publishing a
fork.

## License

Released under the [MIT License](LICENSE). Miro, Obsidian, JSON Canvas, optional
plugins, and Python dependencies retain their own terms and licenses; see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

This is an independent interoperability project. It is not affiliated with,
endorsed by, or sponsored by Miro or Obsidian.
