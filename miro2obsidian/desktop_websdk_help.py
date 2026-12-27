"""Inline instructions and local server for the whole-board Web SDK capture."""

from contextlib import ExitStack

from miro2obsidian.app_setup import APP_URL
from miro2obsidian.websdk_server import running_websdk_server
from miro2obsidian.export_methods import (
    BATCH_HELP, LIMITS, OUTPUT_COVERAGE, REST_COVERAGE, SDK_COVERAGE, UNION_COVERAGE,
)

WEBSDK_COMMAND = "miro2obsidian websdk-serve --port 8766"

INTRO = "The default REST + Web SDK method requires this file. It adds board data that REST may not expose. To continue without it, explicitly select REST only (less data) above."
STEPS = (
    "1. Start the local Web SDK server here and keep this window open until the JSON is downloaded. You can also use one of the terminal commands below.",
    "2. In Developer Hub → Your apps, open the Miro app you created. Save the App URL / SDK URI below, enable SDK authorization if shown, and install / authorize the app in the team that owns this board. Keep the OAuth redirect URI on port 8765.",
    "3. Open the same board in Miro in your browser. In the left toolbar, choose + More apps / + More tools and select your app by the name you gave it (for example, Miro Full Exporter).",
    "4. Choose Export board, then Download JSON. Export selection captures only selected items.",
    "5. Return here, choose that JSON with Browse, and run the export soon afterward. Both captures must describe the same board, be at most 24 hours old and at most 60 minutes apart.",
)
TROUBLESHOOTING = "App missing? Check installation in the board's team. Connection refused? Keep the local server running and check the App URL. Opening localhost alone does not capture a Miro board; open the app inside Miro."
SOURCE_COMMAND = r".\.venv\Scripts\python.exe -m scripts.miro_pipeline websdk-serve --port 8766"
SOURCE_HELP = "From this repository on Windows, run the command below in its folder instead. Keep the terminal open."


class WebSDKHelp:
    def __init__(self, app, parent):
        from miro2obsidian import desktop_ui as ctk

        self.app = app
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.grid(row=1, column=0, columnspan=4, sticky="we", padx=12, pady=4)
        self.frame.grid_columnconfigure(0, weight=1)
        self.notes = []
        self.coverage = ctk.CTkFrame(parent, fg_color="transparent")
        self.coverage.grid(row=6, column=0, columnspan=4, sticky="we", padx=12, pady=4)
        self.coverage.grid_columnconfigure(0, weight=1)
        self.coverage_labels = []
        self.coverage_toggle = ctk.CTkButton(self.coverage, text="What each method saves", command=self.toggle_coverage)
        self.coverage_toggle.grid(row=0, column=0, sticky="w")
        for row, text in enumerate((REST_COVERAGE, SDK_COVERAGE, UNION_COVERAGE, LIMITS, OUTPUT_COVERAGE), 1):
            label = ctk.CTkLabel(self.coverage, text=text, wraplength=640, justify="left", anchor="w")
            label.grid(row=row, column=0, sticky="we", pady=4)
            self.coverage_labels.append(label)
            label.grid_remove()
        self.batch_note = ctk.CTkLabel(parent, text=BATCH_HELP, wraplength=640, justify="left", anchor="w")
        self.batch_note.grid(row=4, column=0, columnspan=4, sticky="we", padx=12, pady=8)
        self.note("How to download the board file", 0, heading=True)
        self.note(INTRO, 6)
        self.note(STEPS[0], 7)
        self.server = None
        self.server_button = ctk.CTkButton(
            self.frame, text="Start Web SDK server", variant="primary", command=self.toggle_server,
        )
        self.server_button.grid(row=0, column=1, sticky="e", padx=6, pady=4)
        self.server_status = ctk.CTkLabel(self.frame, text="", anchor="w", justify="left", wraplength=560)
        self.server_status.grid(row=2, column=0, columnspan=3, sticky="we")
        self.server_status.grid_remove()
        self.quick = ctk.CTkLabel(self.frame, text="Start the server above. In Miro open the board, then More apps → your app → Export board → Download JSON. Choose the file below.",
                                  anchor="w", justify="left", wraplength=570)
        self.quick.grid(row=3, column=0, columnspan=3, sticky="we", pady=4)
        self.details_toggle = ctk.CTkButton(self.frame, text="Setup and troubleshooting", command=self.toggle_details)
        self.details_toggle.grid(row=0, column=2, sticky="e", pady=4)
        self.command, self.command_copy = self.copy_row("Server command", WEBSDK_COMMAND, 16)
        self.note(SOURCE_HELP, 17)
        self.source_command, self.source_copy = self.copy_row("Source-checkout command (Windows)", SOURCE_COMMAND, 18)
        self.note(STEPS[1], 8)
        self.app_url, self.url_copy = self.copy_row("App URL / SDK URI", APP_URL, 9)
        for row, text in enumerate(STEPS[2:], 10):
            self.note(text, row)
        self.note(TROUBLESHOOTING, 13)
        self.feedback = ctk.CTkLabel(self.frame, text="", anchor="w")
        self.feedback.grid(row=14, column=0, columnspan=3, sticky="we", pady=4)
        self.details = [child for child in self.frame.winfo_children()
                        if child.winfo_manager() == "grid" and int(child.grid_info()["row"]) > 4]
        for child in self.details:
            child.grid_remove()
        self.frame.bind("<Configure>", self.resize)
        self.coverage.bind("<Configure>", self.resize_coverage)

    def toggle_details(self):
        opened = bool(self.details[0].winfo_manager())
        for child in self.details:
            child.grid_remove() if opened else child.grid()
        self.details_toggle.configure(text="Setup and troubleshooting" if opened else "Hide instructions")

    def toggle_coverage(self):
        opened = bool(self.coverage_labels[0].winfo_manager())
        for child in self.coverage_labels:
            child.grid_remove() if opened else child.grid()
        self.coverage_toggle.configure(text="What each method saves" if opened else "Hide coverage")

    def stop_server(self):
        if self.server is not None:
            self.server.close()
            self.server = None

    def toggle_server(self):
        if self.server is not None:
            self.stop_server()
            self.server_button.configure(text="Start Web SDK server")
            self.server_status.grid_remove()
            return
        self.server_status.grid()
        try:
            with ExitStack() as stack:
                stack.enter_context(running_websdk_server())
                self.server = stack.pop_all()
        except FileNotFoundError:
            self.server_status.configure(text="Web SDK files are missing. Reinstall Miro Full Exporter.")
        except (OSError, RuntimeError):
            self.server_status.configure(text="Cannot start the server on localhost:8766. Check whether it is already running in a terminal.")
        else:
            self.server_status.configure(text="Server running on localhost:8766. Open the app inside your Miro board.")
            self.server_button.configure(text="Stop Web SDK server")

    def note(self, text, row, *, heading=False):
        from miro2obsidian import desktop_ui as ctk

        kwargs = {"font": ctk.CTkFont(size=18, weight="bold")} if heading else {}
        label = ctk.CTkLabel(self.frame, text=text, wraplength=640, justify="left", anchor="w", **kwargs)
        label.grid(row=row, column=0, columnspan=1 if heading else 3, sticky="we", pady=(8, 4))
        self.notes.append(label)

    def copy_row(self, label, value, row):
        from miro2obsidian import desktop_ui as ctk

        frame = ctk.CTkFrame(self.frame, fg_color="transparent")
        frame.grid(row=row, column=0, columnspan=3, sticky="we", pady=4)
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text=label, anchor="w").grid(row=0, column=0, sticky="we", pady=4)
        entry = ctk.CTkEntry(frame)
        entry.insert(0, value)
        entry.configure(state="readonly")
        entry.grid(row=1, column=0, sticky="we", padx=(0, 8))
        button = ctk.CTkButton(frame, text="Copy", width=100, command=lambda: self.copy(value))
        button.grid(row=1, column=1)
        return entry, button

    def copy(self, value):
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(value)
            self.feedback.configure(text="Copied.")
        except Exception:
            self.feedback.configure(text="Copy failed. Select the address and press Ctrl+C.")

    def resize(self, event):
        for label in (*self.notes, self.quick):
            label.configure(wraplength=max(240, event.width - 16))

    def resize_coverage(self, event):
        for label in (*self.coverage_labels, self.batch_note):
            label.configure(wraplength=max(240, event.width - 16))
