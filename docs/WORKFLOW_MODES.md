# Three ways to run Miro Full Exporter

**English** | [Russian](WORKFLOW_MODES.ru.md)

For your first export, open the [illustrated guide](start.html#en).

The GUI's **Workflow** menu chooses who performs the Miro browser steps. Live
imports default to REST plus a required canonical REST/Web SDK merge, asset
download, and Canvas conversion code. Converting an existing JSON file needs
no Miro access. **Export data** saves JSON and attachments to any folder;
**For Obsidian** adds Canvas conversion and requires a vault destination.
The result offers Miro Canvas as an optional next step. A successful export covers the public API surface, not hidden
Miro internals.

| Workflow | What runs automatically | What may require a person |
|---|---|---|
| **Manual** | Conversion and validation after **Run pipeline** | Miro app setup, OAuth, choosing the board, and Web SDK download |
| **Code automation** | Opens the board and receives the SDK data, reads REST, downloads files, verifies the merge and optionally creates a Canvas | Initial setup, sign-in, permission for local network access, opening the Miro app if needed |
| **Agent** | A configured local agent attempts browser setup, REST plus Web SDK export, conversion, and validation | Account sign-in, MFA, administrator approval, or an unavailable browser tool |

## Manual

Choose a source and Canvas folder in the GUI. For the maximum supported export,
run the [Web SDK exporter](../tools/miro_websdk_exporter/README.md) on the board,
download the **whole-board** JSON, and select it in **Whole-board Web SDK JSON (required)**. The GUI
passes that file to the strict canonical REST/Web SDK merge. A capture from a
different or stale board is rejected. An empty field blocks the default method.
Choose **REST only (less data)** explicitly to skip Web SDK; an old selected file
is then ignored. Offline Existing JSON conversion does not require another capture.

In the GUI, expand **Export method and coverage** on the source page. The
**Whole-board Web SDK JSON (required)** field includes instructions in the same window:

1. Click **Start Web SDK server** and keep the window open until the JSON
   downloads. **Stop Web SDK server** releases the port. If you prefer the
   terminal, run `miro2obsidian websdk-serve --port 8766` and keep it open.
   From this Windows checkout, run
   `.\.venv\Scripts\python.exe -m scripts.miro_pipeline websdk-serve --port 8766`
   in the repository folder instead. Both commands have a **Copy** button.
2. In **Developer Hub → Your apps**, save
   `http://localhost:8766/index.html` as your app's **App URL / SDK URI**
   (also copyable in the GUI), enable SDK authorization if shown, and install /
   authorize it in the board's team. Keep the OAuth redirect on port 8765.
3. Open that board in your browser, choose **+ More apps / + More tools**, and
   open the app under the name you gave it.
4. Choose **Export board**, wait for readiness, click **Download JSON**, return to the desktop
   app, and select it with **Browse**. **Export selection** is not accepted.
5. Run the main export soon afterward: the captures must belong to the same
   board, be at most 24 hours old, and be at most 60 minutes apart.

If the app is missing, check its installation in the board's team. For
`ERR_CONNECTION_REFUSED`, check the server and App URL. Opening the localhost
page outside Miro does not capture the board.

## Optional Miro MCP reads

In Manual or Code automation mode, select **REST + Web SDK + MCP** on
the Source page. For a single link, **MCP only (snapshot)** lets you skip
REST setup, select Miro URL and choose a folder. Lists use the combined method.
See [commands and examples](../README.md#read-miro-mcp-data).

Sign in to MCP separately for the board team. An unattended environment can
provide an MCP-specific token through `MIRO_MCP_ACCESS_TOKEN`. Use
`--mcp-no-browser` to suppress the MCP sign-in window. REST credentials do not
grant MCP access. If denied, check service availability, team selection and
admin settings. To continue without MCP, choose REST + Web SDK and run again.

## Code automation

Use **Automatically** for a single board or a list. A file belongs to one board.
See [export directly from a link](../README.md#export-directly-from-a-link).
No separate server command is needed. The SDK requests original images.
Uploads over 512 MiB require a smaller capture or a manual file. The raw
captures stay under `%LOCALAPPDATA%\miro2obsidian\websdk-captures` on Windows
or the per-user app data directory on other platforms. Set
`MIRO2OBSIDIAN_CAPTURE_DIR` to choose another folder before starting the app.
These local snapshots may contain private content. After checking the final
folder, you can delete the snapshots if you no longer need them.

Choose **Code automation** and connect a Miro app once. The GUI stores only its
access token in the current user's OS vault: Windows Credential Manager, macOS
Keychain, or a supported Linux keyring. It does not save the Client ID or Client
secret. Later runs can reuse access until it expires. The current client does not refresh expiring
tokens. **Switch Miro team** or **Forget saved token** removes
the saved token. The current store holds one Miro connection at a time.

The GUI explains its four steps in the log.

For an agent that can use a browser but cannot control the desktop GUI, start
`miro2obsidian setup-serve --port 8767` and open
`http://127.0.0.1:8767/`. Copy the Client ID and Client secret from your Miro
app into that local form and complete Miro OAuth in the same browser. The form
listens only on loopback, keeps credentials in process memory for the OAuth
exchange, and stores only the resulting access token in the OS vault. The agent
can transfer credentials with browser Copy/Paste without reading their values.
Stop the setup server when connected; future runs use `--stored-token`.

For a scheduled run, invoke the CLI with `--stored-token`; it uses the same
protected token without a browser:

```powershell
miro2obsidian --stored-token --rest-only `
  --board-id <board_id> `
  --source-json <vault>\_miro_sources\board.json `
  --target-dir <vault>\Canvas `
  --vault-root <vault> `
  --format miro-canvas
```

Use the same OS user and vault session for scheduled runs (Task Scheduler,
launchd, or cron). If no OS keyring is available, set `MIRO_ACCESS_TOKEN` in the
process environment and omit `--stored-token`. If Miro revokes the token or the app
is uninstalled, reconnect interactively. The scheduled example explicitly opts
into REST only and may omit board-only data. For a combined export use `--websdk-auto` with a signed-in browser or supply
`--websdk-json <fresh-whole-board.json>` in place of `--rest-only`.
Start the packaged Web SDK server with
`miro2obsidian websdk-serve --port 8766` when capturing a board in Miro.

## Agent

Agent completion requires a verified canonical REST + Web SDK source; an
unavailable capture must produce `needs_user`, rather than an implicit REST-only
success. The source verifier checks the union contract before accepting output.

Choose **Agent** and one Miro board or URL. To use any local agent, set
`MIRO2OBSIDIAN_AGENT_COMMAND` to a JSON array of executable and arguments, or
enter that array under **Configure agent** in the GUI.
The executable receives one JSON request on stdin and writes one JSON response
on stdout. No shell is used. The request includes `protocol_version: 1`, board
URL, vault and output paths, format, `pipeline_command`,
`websdk_server_command`, a temporary `browser_cdp_url`, a plain-language prompt,
and the result schema. The
response contains `status` (`complete`, `needs_user`, or `failed`),
`artifact_path`, `source_json`, and optionally `reason` (`login`, `mfa`,
`admin_approval`, `browser_unavailable`, `agent_network_unavailable`, or `other`). Use absolute paths
for a complete result and null paths otherwise. This protocol allows any agent
or wrapper that can connect to Chromium over CDP; it does not require a particular model or CLI.

Agent mode opens a dedicated Chromium profile in the current OS user's app-data
directory. It reuses that profile on later runs and exposes a random loopback
CDP port only while the agent runs. The first Miro sign-in or MFA in this new
profile still belongs to the account owner. The app checks the Miro dashboard
first, opens Miro's sign-in page when needed, and waits up to five minutes
before starting the agent. A sign-in in another browser does not carry over.
If sign-in is unfinished, Agent mode reports `needs_user: login`; rerun it after
signing in. The app installs Playwright's
Chromium on demand if neither a managed nor a supported system browser is
available. To use an agent adapter that already owns a browser, set
`MIRO2OBSIDIAN_AGENT_BROWSER=external`; its request then has a null
`browser_cdp_url`. `MIRO2OBSIDIAN_BROWSER_PROFILE` can override the profile
location. Never point it at a normal Chrome profile.

Miro Desktop is optional. Agent mode uses its dedicated Chromium whether or not
Miro Desktop is installed, so the browser export path works on machines with
only a browser and on machines with both. Manual exports can use Miro Desktop
when the account and exporter app work there; signing in to Desktop is a
separate session and does not sign in the dedicated Chromium profile.
The [Windows environment test matrix](ENVIRONMENT_TEST_MATRIX.md) records which
paths were actually exercised on this PC.

If the variable is unset, a locally installed Codex CLI is the default adapter,
including with a packaged GUI when its CLI executable is alongside it. The agent receives no Miro secrets in its request, command
arguments, environment, or GUI log. The GUI accepts a complete result only
when the artifact is inside the chosen folder, passes Canvas and file checks,
and has a fresh, complete canonical REST/Web SDK source.

The built-in Codex adapter receives the same CDP endpoint. It does not need to
share this chat's in-app browser. Its Python/Playwright environment still needs
to be able to connect to loopback. With `MIRO2OBSIDIAN_AGENT_BROWSER=external`,
the old read-only browser-tool probe applies; a blocked tool returns
`browser_unavailable` before export.
If the agent cannot reach its service, it reports `agent_network_unavailable`.
An in-app browser attached to this chat is not automatically available to a
separate CLI agent session. Start the packaged GUI directly from the desktop
for live work; a subprocess launched inside a network-restricted Codex sandbox
inherits that network restriction.

Miro may ask for sign-in, MFA, consent, or team administrator approval. The
agent reports `needs_user` in that case; it cannot bypass those requirements.
Miro's published app setup flow creates the developer app in the
[Developer Dashboard](https://developers.miro.com/docs/build-your-first-hello-world-rest-api-app),
so automatic app creation depends on browser UI access. The agent may operate
that UI when available; Code automation starts after the app is connected.
The selected vault must be writable to the agent. An external agent starts a
separate session; it may lack this chat's browser tools or signed-in browser.
Agent mode currently handles one board at a time. The packaged GUI can use a
configured generic adapter or a local Codex CLI.

## Known limitation

The [Windows test matrix](ENVIRONMENT_TEST_MATRIX.md) records a case where the
managed Chromium reached the board URL but remained on Miro's loading screen.
The current URL-based sign-in check does not verify that board controls are
ready. The agent must check the rendered board before claiming a fresh Web SDK
capture; use Code automation with a separately validated whole-board JSON when
the app is absent from that browser's Tools catalog.

Miro's REST and Web SDK APIs do not expose every detail of unsupported board
items. A valid Canvas remains a verified public-API export, not a full Miro
backup. On this Windows test machine, Obsidian held a newly created Canvas
open and caused `WinError 5` during a later rewrite. Close that Canvas in
Obsidian and retry; trust only a run that completes successfully.
