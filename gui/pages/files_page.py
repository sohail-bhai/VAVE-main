"""
My Files screen.

Search covers the folders the user opted into (``file_shares`` and
``knowledge_folders``), in a worker thread, and nothing else. Sources TEJAS
cannot actually read are not offered as filters.
"""
from __future__ import annotations

import threading

import customtkinter as ctk
from gui import icons, theme, ui_queue
from gui.store import store


class FilesPage(ctk.CTkScrollableFrame):
    def __init__(self, parent):
        super().__init__(
            parent,
            fg_color="transparent",
            scrollbar_button_color=theme.CARD_BORDER,
        )
        self.selected_filter = "All"
        self.filter_buttons = {}
        # Tk drops an image nothing references, so glyphs are kept here.
        self._glyphs = []
        self._search_job = None
        self._search_generation = 0

        # 1. Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 12))

        ctk.CTkLabel(
            header,
            text="My Files",
            font=theme.font(20, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="Search by what you remember, not by complicated file paths.",
            font=theme.font(12),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # Pick any file and get a real, expiring link the phone can open.
        ctk.CTkButton(
            header,
            text="Send a file to phone",
            font=theme.font(11, "bold"),
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            width=160,
            height=28,
            command=self._pick_and_send,
        ).pack(anchor="w", pady=(8, 0))

        # 2. Search Box
        search_card = ctk.CTkFrame(
            self,
            fg_color=theme.CARD_BG,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=theme.RADIUS,
        )
        search_card.pack(fill="x", padx=16, pady=(0, 12))

        search_row = ctk.CTkFrame(search_card, fg_color="transparent")
        search_row.pack(fill="x", padx=14, pady=8)

        search_glyph = icons.image("search", theme.ICON, theme.TEXT_MUTED)
        self._glyphs.append(search_glyph)
        ctk.CTkLabel(
            search_row,
            image=search_glyph,
            text="" if search_glyph else "",
            text_color=theme.TEXT_MUTED,
            font=theme.font(13),
        ).pack(side="left", padx=(0, 8))

        self.search_entry = ctk.CTkEntry(
            search_row,
            placeholder_text="Search your files...",
            placeholder_text_color=theme.TEXT_MUTED,
            font=theme.font(13),
            fg_color="transparent",
            border_width=0,
            text_color=theme.TEXT_PRIMARY,
        )
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<KeyRelease>", lambda e: self._queue_search())

        # 3. Source Filter Tabs
        filters_row = ctk.CTkFrame(self, fg_color="transparent")
        filters_row.pack(fill="x", padx=16, pady=(0, 14))

        categories = ["All", "Computer"]
        for cat in categories:
            btn = ctk.CTkButton(
                filters_row,
                text=cat,
                font=theme.font(11, "bold" if cat == "All" else "normal"),
                fg_color=theme.ACCENT if cat == "All" else theme.CARD_BG,
                hover_color=theme.ACCENT_HOVER if cat == "All" else theme.CARD_HOVER,
                text_color=theme.ON_ACCENT if cat == "All" else theme.TEXT_SECONDARY,
                border_width=0 if cat == "All" else 1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
                height=30,
                command=lambda c=cat: self._set_filter(c),
            )
            btn.pack(side="left", padx=3)
            self.filter_buttons[cat] = btn

        # 4. Results Container
        self.results_container = ctk.CTkFrame(self, fg_color="transparent")
        self.results_container.pack(fill="x", padx=16, pady=(0, 20))

        self._render_files()

    def _set_filter(self, category: str):
        self.selected_filter = category
        for cat, btn in self.filter_buttons.items():
            if cat == category:
                btn.configure(
                    fg_color=theme.ACCENT,
                    text_color=theme.ON_ACCENT,
                    border_width=0,
                    font=theme.font(11, "bold"),
                )
            else:
                btn.configure(
                    fg_color=theme.CARD_BG,
                    text_color=theme.TEXT_SECONDARY,
                    border_width=1,
                    font=theme.font(11, "normal"),
                )
        self._render_files()

    def _pick_and_send(self):
        from tkinter import filedialog

        path = filedialog.askopenfilename(
            title="Choose a file for your phone", parent=self.winfo_toplevel())
        if path:
            self._send_path_to_phone(path)

    def _send_to_phone(self, file_item):
        path = file_item.get("path")
        if not path:
            # A search result without a path cannot be copied; ask for one.
            store.add_system_log(
                "That result has no full path, so pick the file instead.", "waiting")
            self._pick_and_send()
            return
        self._send_path_to_phone(path)

    def _send_path_to_phone(self, path):
        """Create a real, expiring download link for the phone.

        Saying "Sent to your phone" without a link was a lie. If the phone
        connection is off, or the result has no path, this says so.
        """
        from assistant.api.server import get_local_server

        server = get_local_server()
        if not server.running:
            store.add_system_log(
                "Turn on the phone connection in My Devices first, then try again.",
                "waiting")
            return

        addresses = server.addresses()
        base = addresses[0] if addresses else f"127.0.0.1:{server.port}"

        # The copy can be large; copying it on the UI thread would freeze the
        # window for the whole transfer.
        def work():
            from assistant import file_handoff
            try:
                result = file_handoff.create(path, base)
            except (OSError, ValueError) as error:
                store.add_system_log(f"Could not prepare that file: {error}",
                                     "waiting")
                return
            store.add_system_log(
                f"Ready for your phone: {result['url']} "
                "(link stops working in 24 hours)", "completed")

        threading.Thread(target=work, daemon=True,
                         name="tejas-handoff").start()

    def _queue_search(self):
        """Search once the typing pauses, not on every key."""
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        # Any in-flight result is now stale.
        self._search_generation += 1
        self._search_job = self.after(180, self._run_search)

    def _run_search(self):
        self._search_job = None
        query = self.search_entry.get().strip()
        self._search_generation += 1
        generation = self._search_generation

        if not query:
            store.set_files([])
            self._render_files()
            return

        self._render_searching()

        def work():
            try:
                from assistant.file_search import search
                files, error = search(query), ""
            except Exception as exc:
                files, error = [], str(exc)
            ui_queue.post_to(
                self, lambda: self._finish_search(generation, files, error))

        threading.Thread(target=work, daemon=True,
                         name="tejas-file-search").start()

    def _finish_search(self, generation, files, error=""):
        if generation != self._search_generation:
            return
        store.set_files(files)
        self._render_files(error)

    def _render_searching(self):
        self._clear_results()
        ctk.CTkLabel(
            self.results_container,
            text="Searching...",
            font=theme.font(12),
            text_color=theme.TEXT_MUTED,
        ).pack(pady=24)

    def _clear_results(self):
        for child in self.results_container.winfo_children():
            child.destroy()

    def _render_files(self, error=""):
        self._clear_results()

        query = self.search_entry.get().strip()
        files = store.files

        # Apply source filter
        if self.selected_filter != "All":
            files = [f for f in files if f.get("source") == self.selected_filter]

        if not files:
            if error:
                message = f"Could not search: {error}"
            elif not query:
                message = ("Type a file name to search the folders you shared "
                           "or added to knowledge folders.")
            else:
                try:
                    from assistant.file_search import roots
                    configured = bool(roots())
                except Exception:
                    configured = False
                message = ("No matching files found. Try another name."
                           if configured else
                           "No folders are set up for file search yet. Add one "
                           "under Settings > Knowledge folders.")
            empty_box = ctk.CTkFrame(self.results_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS)
            empty_box.pack(fill="x", pady=20, padx=4)
            ctk.CTkLabel(
                empty_box,
                text=message,
                font=theme.font(12),
                text_color=theme.TEXT_MUTED,
                pady=30,
                wraplength=520,
            ).pack()
            return

        for file_item in files:
            card = ctk.CTkFrame(
                self.results_container,
                fg_color=theme.CARD_BG,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS,
            )
            card.pack(fill="x", pady=4)

            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=12)

            glyph = icons.image(file_item.get("icon", "file"), theme.ICON,
                                theme.TEXT_SECONDARY)
            self._glyphs.append(glyph)
            ctk.CTkLabel(
                row,
                image=glyph,
                text="" if glyph else "\u25a1",
                fg_color=theme.SURFACE_SUBTLE,
                text_color=theme.TEXT_SECONDARY,
                corner_radius=theme.RADIUS_SM,
                width=32,
                height=32,
            ).pack(side="left", padx=(0, 12))

            info_col = ctk.CTkFrame(row, fg_color="transparent")
            info_col.pack(side="left", fill="both", expand=True)

            ctk.CTkLabel(
                info_col,
                text=file_item.get("name", ""),
                font=theme.font(13, "bold"),
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).pack(anchor="w")

            meta_text = f"{file_item.get('source')} · {file_item.get('folder')} · Modified {file_item.get('modified')} ({file_item.get('size')})"
            ctk.CTkLabel(
                info_col,
                text=meta_text,
                font=theme.font(11),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(anchor="w", pady=(2, 0))

            # Action buttons
            actions_col = ctk.CTkFrame(row, fg_color="transparent")
            actions_col.pack(side="right")

            ctk.CTkButton(
                actions_col,
                text="Send to Phone",
                font=theme.font(11),
                fg_color=theme.MAIN_BG,
                hover_color=theme.CARD_BORDER,
                text_color=theme.TEXT_PRIMARY,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=8,
                width=96,
                height=28,
                command=lambda f=file_item: self._send_to_phone(f),
            ).pack(side="right", padx=(6, 0))

            ctk.CTkButton(
                actions_col,
                text="Open",
                font=theme.font(11, "bold"),
                fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER,
                text_color=theme.ON_ACCENT,
                corner_radius=8,
                width=54,
                height=28,
                command=lambda f=file_item: store.open_drawer("file", f),
            ).pack(side="right")

            card.bind("<Button-1>", lambda e, f=file_item: store.open_drawer("file", f))
            info_col.bind("<Button-1>", lambda e, f=file_item: store.open_drawer("file", f))
