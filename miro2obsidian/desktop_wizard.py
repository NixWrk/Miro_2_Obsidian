"""Contextual navigation around the existing desktop application service."""

from pathlib import Path
import sys
import threading
import webbrowser

from miro2obsidian import desktop_ui as ctk
from Json_2_Canvas.output_formats import MIRO_CANVAS, OUTPUT_FORMATS, RAW_JSON
from miro2obsidian.desktop_actions import open_output_folder, obsidian_uri
from miro2obsidian.export_methods import MCP_ONLY, REST_ONLY, SDK_AUTO, WITH_MCP, websdk_selection_error

EXPORT_DATA = "Export data"
FOR_OBSIDIAN = "For Obsidian"
MIRO_CANVAS_URL = "https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas"


class GuidedWorkflow:
    def __init__(self, app):
        self.app = app
        self.step = 0
        self.busy = False
        self.connected = False
        self.boards_ready = False
        self.canvas_format = MIRO_CANVAS
        self.result_frame = None
        app.workspace = ctk.build_workspace(app)
        app.workspace.grid_columnconfigure(0, weight=1)
        self.pages = [ctk.CTkFrame(app.workspace, fg_color="transparent") for _ in range(4)]
        for page in self.pages:
            page.grid_columnconfigure(1, weight=1)
        self.advanced = ctk.CTkFrame(self.pages[2])
        self.export_options = ctk.CTkFrame(self.pages[2], fg_color="transparent")
        self.sdk = ctk.CTkFrame(self.pages[1])
        self.sdk.grid_columnconfigure(1, weight=1)
        self.sdk_open = True
        self.advanced_open = False
        self.error = ctk.CTkLabel(app.action_bar, text="", anchor="w", wraplength=700)
        self.error.grid(row=1, column=0, columnspan=4, sticky="we", padx=12, pady=4)
        self.back = ctk.CTkButton(app.action_bar, text="Back", command=self.previous)
        self.next = ctk.CTkButton(app.action_bar, text="Continue", variant="primary", command=self.advance)

    def finish(self):
        a = self.app
        self.first_steps = ctk.CTkFrame(self.pages[0], fg_color="transparent")
        self.first_steps.grid(row=8, column=0, columnspan=4, sticky="we", padx=12, pady=12)
        ctk.CTkLabel(self.first_steps, text="Before you start", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w")
        for line in (
            "1. Connect your Miro app to the team that owns the board. The setup wizard shows the settings to copy.",
            "2. For the most data, download the whole board inside Miro. Choose REST only to skip that file and collect less data.",
            "3. Choose an export folder. You can create an Obsidian Canvas later, even offline.",
        ):
            ctk.CTkLabel(self.first_steps, text=line, wraplength=600, justify="left").pack(anchor="w", pady=5)
        actions = ctk.CTkFrame(self.pages[0], fg_color="transparent")
        actions.grid(row=9, column=0, columnspan=4, sticky="w", padx=12, pady=4)
        self.connect = ctk.CTkButton(actions, text="Set up Miro app", command=a.open_miro_setup)
        self.connect.grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.offline = ctk.CTkButton(actions, text="Use a saved export", command=self.use_export)
        self.offline.grid(row=0, column=1, sticky="w", padx=(0, 10))
        self.verify_button = ctk.CTkButton(actions, text="Check a saved export", command=self.choose_export)
        self.verify_button.grid(row=0, column=2, sticky="w")
        self.guide = ctk.CTkButton(self.pages[0], text="Illustrated guide", command=self.open_guide)
        if self.guide_file().is_file():
            self.guide.grid(row=10, column=0, columnspan=4, sticky="w", padx=12, pady=10)
        self.source_hint = ctk.CTkLabel(self.pages[1], text="Choose a Miro board or an existing export.", anchor="w")
        self.source_hint.grid(row=0, column=0, columnspan=4, sticky="we", padx=12, pady=12)
        self.destination_hint = ctk.CTkLabel(self.pages[2], text="Choose any folder for the JSON and attachments.", anchor="w")
        self.destination_hint.grid(
            row=0, column=0, columnspan=4, sticky="we", padx=12, pady=16)
        ctk.CTkLabel(self.pages[2], text="Destination").grid(row=1, column=0, sticky="e", padx=8, pady=8)
        a.export_purpose = ctk.CTkOptionMenu(self.pages[2], values=[EXPORT_DATA, FOR_OBSIDIAN], command=self.purpose_changed)
        a.export_purpose.set(EXPORT_DATA)
        a.export_purpose.grid(row=1, column=1, columnspan=3, sticky="we", padx=8, pady=8)
        ctk.CTkLabel(self.pages[3], text="Export progress", font=ctk.CTkFont(size=28, weight="bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=12, pady=16)
        self.advanced_toggle = ctk.CTkButton(self.pages[2], text="Advanced settings", command=self.toggle_advanced)
        self.advanced_toggle.grid(row=7, column=0, columnspan=4, sticky="w", padx=12, pady=16)
        self.export_options.grid(row=9, column=0, columnspan=4, sticky="we", padx=12, pady=8)
        # Vault discovery is automatic, so its disabled controls add no decision.
        a.vault_root.grid_remove()
        a.vault_root_button.grid_remove()
        for child in self.pages[2].winfo_children():
            if isinstance(child, ctk.CTkLabel) and getattr(child, "_original_text", "") == "Vault root (auto)":
                child.grid_remove()
        self.sdk_toggle = ctk.CTkButton(self.pages[1], text="Export method and coverage", command=self.toggle_sdk)
        self.sdk_toggle.grid(row=1, column=3, sticky="e", padx=10, pady=6)
        self.connection_extras = []
        for child in a.account_frame.winfo_children():
            if getattr(child, "_original_text", "") in {"Switch Miro team", "Forget saved token"}:
                self.connection_extras.append(child)
                child.grid_remove()
        self.connection_open = False
        ctk.CTkButton(a.account_frame, text="Connection options", command=self.toggle_connection).grid(
            row=1, column=3, sticky="e", padx=10, pady=7)
        for row, child in enumerate(self.connection_extras, 4):
            child.grid(row=row, column=0, columnspan=4, sticky="w", padx=10, pady=7)
            child.grid_remove()
        self.order_source_controls()
        self.context()
        self.show(0)

    def guide_file(self):
        root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
        local = root / "docs" / "start.html"
        if local.is_file():
            return local
        bundled = Path(getattr(sys, "_MEIPASS", sys.prefix))
        return bundled / "share" / "miro2obsidian" / "docs" / "start.html"

    def open_guide(self):
        language = self.app.ui.preferences["language"]
        webbrowser.open(self.guide_file().as_uri() + "#" + language)

    def use_export(self):
        self.app.source_mode.set("Existing JSON")
        self.source_changed("Existing JSON")
        self.show(1)

    def choose_export(self):
        selected = ctk.filedialog.askopenfilename(filetypes=[("JSON files", "*.json")])
        if selected:
            self.verify(Path(selected))

    def verify(self, path):
        from miro2obsidian.application import inspect_existing_source

        self.verify_button.configure(state="disabled")
        self.error.configure(text="Checking the JSON and its files…")

        def finish(message):
            self.error.configure(text=message)
            self.verify_button.configure(state="normal")

        def check():
            try:
                payload, status = inspect_existing_source(path)
                if status["issues"]:
                    if isinstance(payload, dict) and payload.get("source_surface") == "miro_mcp":
                        from miro2obsidian.application import verify_mcp_snapshot

                        verify_mcp_snapshot(payload, source_json=path)
                        message = "MCP snapshot verified. For Canvas, export with REST + Web SDK."
                    elif isinstance(payload, dict) and payload.get("source_surface") == "web_sdk":
                        message = "This is the file from inside Miro. Choose a Miro board and select it under REST + Web SDK to finish the export."
                    else:
                        message = "Cannot verify this export. Select the final JSON from the export folder and keep the matching files beside it."
                elif "files" not in status["assets"]:
                    message = "Files found. This older export has no checksums to check for changes."
                else:
                    message = "Export verified. The files match the JSON. You can move them together or create a Canvas."
            except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                message = "Cannot verify this export. Select the final JSON from the export folder and keep the matching files beside it."
            self.app.after(0, finish, message)

        threading.Thread(target=check, daemon=True).start()

    def order_source_controls(self):
        """Place prerequisites before the choices they unlock, in reading order."""
        a = self.app
        page = self.pages[1]
        for child in page.winfo_children():
            if getattr(child, "_original_text", "") == "Source" or child is a.source_mode:
                child.grid_configure(row=1)
        if hasattr(a, "connection_label"):
            a.connection_label.grid_configure(row=2)
        a.path_frame.grid_configure(row=3)
        self.refresh_button = None
        for child in a.account_frame.winfo_children():
            text = getattr(child, "_original_text", "")
            if text == "Set up Miro app":
                child.grid_configure(row=0, column=0, columnspan=4, sticky="w")
            elif text in {"Refresh boards", "Authenticate / refresh"}:
                self.refresh_button = child
                child.grid_configure(row=1, column=0, columnspan=3, sticky="w")
            elif text == "Board":
                child.grid_configure(row=2, column=0)
        a.board_menu.grid_configure(row=2, column=1, columnspan=3)
        a.board_menu.configure(state="disabled")
        for frame in (a.url_frame, a.url_list_frame):
            for child in frame.winfo_children():
                child.grid_configure(row=int(child.grid_info()["row"]) + 1)
            ctk.CTkButton(frame, text="Set up Miro app", variant="primary", command=a.open_miro_setup).grid(
                row=0, column=0, columnspan=4, sticky="w", padx=10, pady=7)
        if hasattr(a, "connection_label") and self.refresh_button:
            self.refresh_button.configure(state="disabled")

    def connection_changed(self, connected):
        self.connected = connected
        if self.refresh_button:
            self.refresh_button.configure(state="normal" if connected else "disabled")
        if not connected:
            self.boards_loaded(False)
        self.context()

    def boards_loaded(self, ready):
        self.boards_ready = ready
        self.app.board_menu.configure(state="normal" if ready else "disabled")
        self.context()

    def show(self, step):
        self.step = step
        for page in self.pages:
            page.grid_remove()
        self.pages[step].grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        self.error.configure(text="")
        for index, label in enumerate(self.app.journey_labels):
            label.configure(fg_color="#403654" if index == step else "transparent")
        self.back.grid(row=2, column=0, sticky="w", padx=12, pady=12)
        self.back.configure(state="disabled" if step == 0 or self.busy else "normal")
        self.next.grid_remove()
        self.app.run_button.grid_remove()
        if step < 2:
            self.next.grid(row=2, column=2, sticky="e", padx=12, pady=12)
        else:
            self.app.run_button.grid(row=2, column=2, sticky="e", padx=12, pady=12)
        if hasattr(self.app, "copy_agent_button"):
            self.app.copy_agent_button.grid_remove()
            if step == 2 and self.app.workflow_mode.get() == "Agent":
                self.app.copy_agent_button.grid(row=2, column=1, padx=12, pady=12)
        self.app.workspace._parent_canvas.yview_moveto(0)

    def previous(self):
        if not self.busy:
            self.show(max(0, self.step - 1))

    def source_error(self):
        a = self.app
        mode = a.source_mode.get()
        if mode == "Miro account" and not a.selected_account_board_id:
            return "Connect to Miro and choose a board first."
        if mode == "Miro URL" and not a.board_id.get().strip():
            return "Paste your Miro board URL first."
        if mode in {"Existing JSON", "Miro URL list"}:
            entry = a.json_path if mode == "Existing JSON" else a.url_list_path
            if not Path(entry.get().strip()).is_file():
                return "Choose an existing source file first."
        return self.export_source_error()

    def export_source_error(self):
        a = self.app
        return websdk_selection_error(
            source_mode=a.source_mode.get(), workflow_mode=a.workflow_mode.get(),
            method=a.export_method.get(), path=a.websdk_path.get().strip(),
            automatic=a.websdk_choice.get() == SDK_AUTO,
            allow_missing_assets=a.allow_missing_assets.get(),
        )

    def advance(self):
        if self.busy:
            return
        error = self.source_error() if self.step == 1 else ""
        if error:
            self.sdk_open = True
            self.context()
            self.error.configure(text=error)
        else:
            self.show(min(2, self.step + 1))

    def start(self):
        if self.busy:
            return
        error = self.source_error()
        if error:
            self.show(1)
        elif not self.app.target_dir.get().strip():
            error = "Choose an export folder first."
            self.show(2)
        if error:
            self.sdk_open = True
            self.context()
            self.error.configure(text=error)
            return
        if self.result_frame is not None:
            self.result_frame.destroy()
            self.result_frame = None
        self.show(3)
        self.app.run_pipeline()

    def set_busy(self, busy):
        self.busy = busy
        self.app.run_button.configure(state="disabled" if busy else "normal")
        self.back.configure(state="disabled" if busy or self.step == 0 else "normal")
        self.next.configure(state="disabled" if busy else "normal")
        self.app.workflow_mode.configure(state="disabled" if busy else "normal")
        self.app.source_mode.configure(state="disabled" if busy else "normal")
        self.app.export_purpose.configure(state="disabled" if busy else "normal")
        self.app.output_format.configure(state="disabled" if busy else "normal")
        self.app.export_method.configure(state="disabled" if busy else "normal")
        self.app.websdk_choice.configure(state="disabled" if busy else "normal")

    def toggle_advanced(self):
        self.advanced_open = not self.advanced_open
        if self.advanced_open:
            self.advanced.grid(row=8, column=0, columnspan=4, sticky="we", padx=12, pady=8)
        else:
            self.advanced.grid_remove()

    def toggle_sdk(self):
        self.sdk_open = not self.sdk_open
        self.context()

    def toggle_connection(self):
        self.connection_open = not self.connection_open
        for child in self.connection_extras:
            child.grid() if self.connection_open else child.grid_remove()

    def workflow_changed(self, mode):
        self.app.on_workflow_mode_changed(mode)
        for control in (self.first_steps, self.offline, self.connect):
            control.grid_remove() if mode == "Agent" else control.grid()
        values = ["Miro account", "Miro URL"]
        if mode != "Agent":
            values += ["Miro URL list", "Existing JSON"]
        self.app.source_mode.configure(values=values)
        if self.app.source_mode.get() not in values:
            self.app.source_mode.set(values[0])
            self.source_changed(values[0])
        self.context()
        self.show(self.step)

    def source_changed(self, mode):
        self.app.on_source_mode_changed(mode)
        self.context()

    def purpose_changed(self, purpose):
        a = self.app
        if purpose == EXPORT_DATA:
            if a.output_format.get() != RAW_JSON:
                self.canvas_format = a.output_format.get()
            a.output_format.configure(values=list(OUTPUT_FORMATS))
            a.output_format.set(RAW_JSON)
        else:
            a.output_format.set(self.canvas_format)
        self.context()

    def format_changed(self, mode):
        self.app.on_format_changed(mode)
        self.context()

    def context(self):
        a = self.app
        if not hasattr(a, "export_purpose"):
            return  # The source controls are initialized before finish().
        agent = a.workflow_mode.get() == "Agent"
        miro = a.source_mode.get() != "Existing JSON"
        if not miro and a.output_format.get() == RAW_JSON:
            a.output_format.set(self.canvas_format)
        raw_export = a.output_format.get() == RAW_JSON
        snapshot = miro and not agent and a.export_method.get() == MCP_ONLY
        if snapshot and not raw_export:
            self.canvas_format = a.output_format.get()
            a.output_format.set(RAW_JSON)
            raw_export = True
        choices = [EXPORT_DATA] if snapshot else ([EXPORT_DATA, FOR_OBSIDIAN] if miro else [FOR_OBSIDIAN])
        a.export_purpose.configure(values=choices)
        a.export_purpose.set(EXPORT_DATA if raw_export else FOR_OBSIDIAN)
        if not raw_export:
            self.canvas_format = a.output_format.get()
        a.output_format.configure(values=[RAW_JSON] if snapshot else (list(OUTPUT_FORMATS) if raw_export else [value for value in OUTPUT_FORMATS if value != RAW_JSON]))
        a.on_format_changed(a.output_format.get())
        a.destination_label.configure(text="Export folder" if raw_export else "Canvas folder")
        self.destination_hint.configure(
            text="Your JSON and files go in _miro_sources. To keep an earlier export, choose a new folder."
            if raw_export else "Choose a folder inside your Obsidian vault.",
            wraplength=570, justify="left",
        )
        for widget in (a.output_format, a.format_label):
            widget.grid_remove() if raw_export else widget.grid()
        # Export controls stay available independently of Canvas layout settings.
        for column, widget in enumerate((a.allow_missing_assets_checkbox, a.stable_items_checkbox)):
            widget.grid(row=0, column=column, sticky="w", padx=8, pady=8)
        a.agent_settings_button.grid() if agent else a.agent_settings_button.grid_remove()
        if hasattr(a, "connection_label"):
            a.connection_label.grid() if miro else a.connection_label.grid_remove()
        a.stable_items_checkbox.grid() if miro and not snapshot else a.stable_items_checkbox.grid_remove()
        if snapshot:
            a.allow_missing_assets_checkbox.grid_remove()
        for control in a.url_frame.winfo_children():
            if getattr(control, "_original_text", "") in {"Authenticate", "Set up Miro app"}:
                control.grid_remove() if snapshot else control.grid()
        a.board_id.grid_configure(columnspan=3 if snapshot else 2)
        a.install_obsidian_plugins_checkbox.grid() if a.output_format.get() == "advanced-canvas" else a.install_obsidian_plugins_checkbox.grid_remove()
        # SDK capture is relevant only to Miro workflows handled by this app.
        sdk = (a.source_mode.get() in {"Miro URL", "Miro URL list"} or
               (a.source_mode.get() == "Miro account" and self.boards_ready)) and not agent
        if sdk:
            self.source_hint.grid_remove()
            a.source_mode.grid_configure(columnspan=2)
            self.sdk_toggle.grid()
        else:
            self.sdk_toggle.grid_remove()
            a.source_mode.grid_configure(columnspan=3)
            self.source_hint.grid()
        a.websdk_help.coverage.grid_remove() if snapshot else a.websdk_help.coverage.grid()
        if sdk and self.sdk_open:
            self.sdk.grid(row=5, column=0, columnspan=4, sticky="we", padx=12, pady=8)
        else:
            self.sdk.grid_remove()
        combined = a.export_method.get() not in {REST_ONLY, MCP_ONLY}
        a.mcp_hint.grid() if a.export_method.get() == WITH_MCP else a.mcp_hint.grid_remove()
        a.mcp_only_hint.grid() if a.export_method.get() == MCP_ONLY else a.mcp_only_hint.grid_remove()
        automatic = combined and a.websdk_choice.get() == SDK_AUTO
        batch = a.source_mode.get() == "Miro URL list"
        from_file = combined and not automatic and not batch
        a.websdk_choice.grid() if combined else a.websdk_choice.grid_remove()
        a.websdk_auto_hint.grid() if automatic else a.websdk_auto_hint.grid_remove()
        for child in (a.websdk_file_label, a.websdk_path, a.websdk_browse, a.websdk_help.frame):
            child.grid() if from_file else child.grid_remove()
        a.websdk_help.batch_note.grid() if combined and batch and not automatic else a.websdk_help.batch_note.grid_remove()
        if raw_export:
            self.advanced.grid_remove()
            self.advanced_toggle.grid_remove()
        else:
            self.advanced_toggle.grid()
            if self.advanced_open:
                self.advanced.grid(row=8, column=0, columnspan=4, sticky="we", padx=12, pady=8)

    def show_mcp_result(self, path, coverage):
        if self.result_frame is not None:
            self.result_frame.destroy()
        self.result_frame = ctk.CTkFrame(self.pages[3], fg_color="transparent")
        self.result_frame.grid(row=1, column=0, columnspan=4, sticky="we", padx=12, pady=12)
        for text in ("MCP snapshot saved", "For Canvas, export with REST + Web SDK.",
                     f"Miro MCP reads saved: {coverage['successful_calls']}",
                     f"Miro MCP limitations: {coverage['limitations']}", str(path)):
            ctk.CTkLabel(self.result_frame, text=text, wraplength=690, justify="left").pack(anchor="w", pady=4)
        ctk.CTkButton(self.result_frame, text="Open folder", command=lambda: self.open_result(path.parent)).pack(anchor="w")

    def show_result(self, path, source_json, output_format, *, degraded=False, results=()):
        """Offer actions on the written export without running another import."""
        if self.result_frame is not None:
            self.result_frame.destroy()
        self.result_frame = ctk.CTkFrame(self.pages[3], fg_color="transparent")
        self.result_frame.grid(row=1, column=0, columnspan=4, sticky="we", padx=12, pady=12)
        title = "Written with gaps" if degraded else "Export complete"
        ctk.CTkLabel(self.result_frame, text=title, font=ctk.CTkFont(size=22, weight="bold")).pack(anchor="w", pady=8)
        summary = "JSON, comments, attachments and source evidence are saved." if output_format == RAW_JSON else "The Canvas and its source export are saved."
        ctk.CTkLabel(self.result_frame, text=summary, wraplength=700, justify="left").pack(anchor="w", pady=4)
        if degraded:
            ctk.CTkLabel(self.result_frame, text="Some source data or required assets are missing. See the export log for details.", wraplength=700, justify="left").pack(anchor="w", pady=4)
        if results:
            lines = []
            if len(results) > 1:
                lines.append(f"Boards saved: {len(results)}")
                path = source_json.parent if output_format == RAW_JSON else path.parent.parent
            if results[0].source_surface == "rest":
                lines.append("REST only (less data)")
            elif results[0].source_surface == "canonical":
                if "miro_mcp" in results[0].completeness:
                    lines.append(WITH_MCP)
                    count = sum(item.completeness["miro_mcp"]["successful_calls"] for item in results)
                    lines.append(f"Miro MCP reads saved: {count}")
                else:
                    lines.append("REST + Web SDK")
            lines.extend((
                f"Items: {sum(item.item_count for item in results)}",
                f"Comment threads: {sum(item.comment_count for item in results)}",
            ))
            assets = [item.completeness.get("assets") or {} for item in results]
            if all(isinstance(a, dict) and isinstance(a.get("files"), dict) for a in assets):
                lines.append(f"Files with checksums: {sum(len(a['files']) for a in assets)}")
            for key, label in (("image_previews", "Image previews substituted for originals"),
                               ("optional_failed", "Unavailable optional embed previews")):
                count = sum(item.asset_stats.get(key, 0) for item in results)
                if count:
                    lines.append(f"{label}: {count}")
            for key, label in (("mcp_limitations", "Miro MCP limitations"),
                               ("rest_unavailable", "Unavailable additional REST reads"),
                               ("sdk_unavailable", "Unavailable additional Web SDK reads"),
                               ("accessibility_truncated", "Boards with partial accessibility checks")):
                count = sum(item.read_limits.get(key, 0) for item in results)
                if count:
                    lines.append(f"{label}: {count}")
            ctk.CTkLabel(self.result_frame, text="\n".join(lines), justify="left").pack(anchor="w", pady=4)
        if output_format == RAW_JSON:
            ctk.CTkLabel(self.result_frame, text="Keep each JSON and its matching _files folder together.", wraplength=700, justify="left").pack(anchor="w", pady=4)
        ctk.CTkLabel(self.result_frame, text=str(path), wraplength=700, justify="left").pack(anchor="w", pady=4)
        folder = path if len(results) > 1 else path.parent
        ctk.CTkButton(self.result_frame, text="Open folder", command=lambda: self.open_result(folder)).pack(anchor="w", pady=6)
        if output_format != RAW_JSON and len(results) <= 1:
            ctk.CTkButton(self.result_frame, text="Open in Obsidian", variant="primary", command=lambda: webbrowser.open(obsidian_uri(path))).pack(anchor="w", pady=6)
        if source_json and output_format == RAW_JSON and len(results) <= 1:
            ctk.CTkButton(self.result_frame, text="Prepare for Miro Canvas", command=lambda: self.prepare_canvas(source_json)).pack(anchor="w", pady=6)
        ctk.CTkLabel(self.result_frame, text="Work with this board in Obsidian using Miro Canvas: sticky notes, shapes and comments.", wraplength=700, justify="left").pack(anchor="w", pady=(14, 4))
        ctk.CTkButton(self.result_frame, text="Learn about Miro Canvas", command=lambda: webbrowser.open(MIRO_CANVAS_URL)).pack(anchor="w", pady=6)
        ctk.CTkButton(self.result_frame, text="Export another board", command=lambda: self.show(1)).pack(anchor="w", pady=6)
        self.show(3)
        self.app.run_button.grid_remove()

    def open_result(self, folder):
        try:
            open_output_folder(folder)
        except OSError as exc:
            self.app._log(f"Could not open the folder: {exc}")

    def prepare_canvas(self, source_json):
        if self.busy:
            return
        a = self.app
        a.workflow_mode.set("Manual")
        self.workflow_changed("Manual")
        a.source_mode.set("Existing JSON")
        a._set_entry(a.json_path, str(source_json))
        a.output_format.set(MIRO_CANVAS)
        self.source_changed("Existing JSON")
        a._set_entry(a.target_dir, "")
        a._set_entry(a.vault_root, "", disabled=True)
        self.show(2)
