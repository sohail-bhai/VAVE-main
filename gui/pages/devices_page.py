"""
My Devices screen.
Shows connected user hardware in human-friendly cards, and is where a phone
is connected to this computer.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import customtkinter as ctk

from assistant.api.server import get_local_server
from gui import icons, theme
from gui.store import store


class DevicesPage(ctk.CTkScrollableFrame):
    def __init__(self, parent):
        super().__init__(
            parent,
            fg_color="transparent",
            scrollbar_button_color=theme.CARD_BORDER,
        )

        self.server = get_local_server()
        # Tk drops an image nothing references, so glyphs are kept here.
        self._glyphs = []

        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 16))

        ctk.CTkLabel(
            header,
            text="My Devices",
            font=theme.font(20, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text=f"These are the devices {PRODUCT} can work with.",
            font=theme.font(12),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # One button for the stale pairings that pile up over time.
        self.offline_button = ctk.CTkButton(
            header,
            text="Forget offline devices",
            font=theme.font(11, "bold"),
            fg_color=theme.MAIN_BG,
            hover_color=theme.DANGER_LIGHT,
            text_color=theme.DANGER,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            width=180,
            height=28,
            command=self._forget_offline,
        )
        self.offline_button.pack(anchor="w", pady=(8, 0))
        self._refresh_offline_button()

        store.refresh_devices()
        store.subscribe(self._on_store_event)

        self._build_phone_card()

        # Device Cards Grid (2 columns)
        self.grid_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.grid_frame.pack(fill="x", padx=16, pady=(0, 20))
        self.grid_frame.grid_columnconfigure((0, 1), weight=1, uniform="dev")

        self._render_grid()

    def _on_store_event(self, event, data):
        if event == "devices_updated":
            self._render_grid()

    def _render_grid(self):
        if not hasattr(self, "grid_frame"):
            return
        for widget in self.grid_frame.winfo_children():
            widget.destroy()
        for idx, dev in enumerate(store.devices):
            r = idx // 2
            c = idx % 2
            self._create_device_card(self.grid_frame, dev, r, c)
        self._refresh_offline_button()

    def _refresh_offline_button(self):
        if not hasattr(self, "offline_button"):
            return
        offline = [d for d in store.devices
                   if d.get("id") != "dev-local" and d.get("status") == "Offline"]
        self.offline_button.configure(
            text=f"Forget {len(offline)} offline device"
                 + ("s" if len(offline) != 1 else ""),
            state="normal" if offline else "disabled",
        )

    def _forget_offline(self):
        from tkinter import messagebox

        offline = [d for d in store.devices
                   if d.get("id") != "dev-local" and d.get("status") == "Offline"]
        if not offline:
            return
        names = ", ".join(str(d.get("name", "device")) for d in offline[:4])
        if len(offline) > 4:
            names += f" and {len(offline) - 4} more"
        # Removing a pairing throws away its token; that phone must pair again.
        if not messagebox.askyesno(
                "Forget offline devices",
                f"Forget {len(offline)} offline device(s)?\n\n{names}\n\n"
                "Each one will have to pair again to reconnect.",
                parent=self.winfo_toplevel()):
            return
        store.forget_offline_devices()

    def _rotate_device_token(self, device_id: str):
        token = store.rotate_device_token(device_id)
        if token:
            self._render_grid()

    def _forget_device(self, device_id: str, name: str):
        from tkinter import messagebox

        if not messagebox.askyesno(
                "Forget device",
                f"Forget {name}?\n\nIts access token stops working and it must "
                "pair again to reconnect.",
                parent=self.winfo_toplevel()):
            return
        # refresh_devices() notifies the grid, so no manual redraw here.
        store.forget_device(device_id, name)

    def _check_device(self, device_id: str):
        """Verify the pairing locally, and say exactly what was checked."""
        result = store.test_device(device_id)
        store.add_system_log(result["message"],
                             "completed" if result["ok"] else "waiting")
        self._render_grid()

    def _rename_device(self, device_id: str, current: str):
        from tkinter import simpledialog

        name = simpledialog.askstring(
            "Rename device",
            "What should this device be called?",
            initialvalue=current,
            parent=self.winfo_toplevel(),
        )
        if name and name.strip() and name.strip() != current:
            store.rename_device(device_id, name)

    # -- connecting a phone -------------------------------------------------

    def _build_phone_card(self):
        """Start the local server, and show what to type on the phone.

        The phone talks to this app, not to a second copy of VAVE: the server
        runs inside this process, so a task started on the phone appears here.
        """
        card = ctk.CTkFrame(
            self,
            fg_color=theme.CARD_BG,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=theme.RADIUS,
        )
        card.pack(fill="x", padx=16, pady=(0, 16))

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=16, pady=16)

        title_row = ctk.CTkFrame(inner, fg_color="transparent")
        title_row.pack(fill="x")

        phone_glyph = icons.image("phone", theme.ICON, theme.TEXT_PRIMARY)
        self._glyphs.append(phone_glyph)
        ctk.CTkLabel(
            title_row,
            image=phone_glyph,
            text="  Connect your phone" if phone_glyph else "Connect your phone",
            compound="left",
            font=theme.font(14, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(side="left")

        self.server_badge = ctk.CTkLabel(
            title_row,
            text="● Off",
            font=theme.font(11, "bold"),
            text_color=theme.TEXT_MUTED,
            fg_color=theme.MAIN_BG,
            corner_radius=theme.RADIUS_SM,
            padx=10,
            pady=3,
        )
        self.server_badge.pack(side="right")

        self.server_detail = ctk.CTkLabel(
            inner,
            text="Turn this on to reach this computer's files and tasks from "
                 "your phone on the same Wi-Fi.",
            font=theme.font(11),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
            justify="left",
            wraplength=520,
        )
        self.server_detail.pack(fill="x", pady=(6, 10))

        buttons = ctk.CTkFrame(inner, fg_color="transparent")
        buttons.pack(fill="x")

        self.server_button = ctk.CTkButton(
            buttons,
            text="Turn on",
            font=theme.font(11, "bold"),
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT,
            corner_radius=8,
            width=110,
            height=30,
            command=self._toggle_server,
        )
        self.server_button.pack(side="left", padx=(0, 8))

        self.pair_button = ctk.CTkButton(
            buttons,
            text="Show pairing code",
            font=theme.font(11, "bold"),
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            width=150,
            height=30,
            command=self._show_pairing_code,
        )
        self.pair_button.pack(side="left")

        self.pair_label = ctk.CTkLabel(
            inner,
            text="",
            font=theme.font(12, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
            justify="left",
            wraplength=520,
        )
        self.pair_label.pack(fill="x", pady=(10, 0))

        self._refresh_server_card()

    def _refresh_server_card(self):
        running = self.server.running
        self.server_badge.configure(
            text="● On" if running else "● Off",
            text_color=theme.SUCCESS if running else theme.TEXT_MUTED,
            fg_color=theme.SUCCESS_LIGHT if running else theme.MAIN_BG,
        )
        self.server_button.configure(text="Turn off" if running else "Turn on")
        self.pair_button.configure(state="normal" if running else "disabled")

        if running:
            addresses = self.server.addresses()
            typed = addresses[0] if addresses else f"this computer:{self.server.port}"
            self.server_detail.configure(
                text=f"On your phone, enter  {typed}  then tap Connect. "
                     "Both devices must be on the same Wi-Fi.")
        elif self.server.error:
            self.server_detail.configure(text=self.server.error)
        else:
            self.server_detail.configure(
                text="Turn this on to reach this computer's files and tasks "
                     "from your phone on the same Wi-Fi.")

    def _toggle_server(self):
        if self.server.running:
            self.server.stop()
            self.pair_label.configure(text="")
            store.add_system_log("Phone connection turned off", "completed")
        elif self.server.start():
            addresses = self.server.addresses()
            store.add_system_log(
                f"Phone connection ready at {addresses[0]}" if addresses
                else "Phone connection ready", "completed")
        else:
            # Say why rather than leaving the button looking stuck.
            store.add_system_log(
                f"Could not start the phone connection. {self.server.error}", "failed")
        self._refresh_server_card()

    def _show_pairing_code(self):
        code, expires_in = self.server.pairing_code()
        if not code:
            self.pair_label.configure(
                text="Turn the phone connection on first.",
                text_color=theme.TEXT_SECONDARY)
            return

        minutes = max(1, expires_in // 60)
        self.pair_label.configure(
            text=f"Type this code on your phone:   {code}      "
                 f"(it stops working in {minutes} minutes)",
            text_color=theme.TEXT_PRIMARY)
        store.add_system_log("Showed a pairing code for a new phone", "completed")

    def _create_device_card(self, parent, dev, r, c):
        card = ctk.CTkFrame(
            parent,
            fg_color=theme.CARD_BG,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=theme.RADIUS,
        )
        card.grid(row=r, column=c, padx=6, pady=6, sticky="nsew")

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=16, pady=16)

        # Top row: icon + name + status
        top_row = ctk.CTkFrame(inner, fg_color="transparent")
        top_row.pack(fill="x")

        is_live = dev.get("status") in ("Online", "Connected")
        glyph = icons.image(dev.get("icon", "monitor"), theme.ICON,
                            theme.ACCENT_DEEP if is_live else theme.TEXT_MUTED)
        self._glyphs.append(glyph)
        ctk.CTkLabel(
            top_row,
            image=glyph,
            text="" if glyph else dev.get("name", "D")[0],
            fg_color=theme.ACCENT_LIGHT if is_live else theme.SURFACE_SUBTLE,
            text_color=theme.ACCENT_DEEP if is_live else theme.TEXT_MUTED,
            corner_radius=theme.RADIUS_SM,
            width=32,
            height=32,
        ).pack(side="left", padx=(0, 12))

        title_col = ctk.CTkFrame(top_row, fg_color="transparent")
        title_col.pack(side="left", fill="both", expand=True)

        ctk.CTkLabel(
            title_col,
            text=dev.get("name", "Device"),
            font=theme.font(14, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        st_row = ctk.CTkFrame(title_col, fg_color="transparent")
        st_row.pack(anchor="w")

        is_online = dev.get("status") in ["Online", "Connected"]
        ctk.CTkLabel(
            st_row,
            text="●",
            font=theme.font(9, "bold"),
            text_color=theme.SUCCESS if is_online else theme.TEXT_MUTED,
        ).pack(side="left", padx=(0, 4))

        ctk.CTkLabel(
            st_row,
            text=dev.get("status", "Offline"),
            font=theme.font(11),
            text_color=theme.TEXT_SECONDARY,
        ).pack(side="left")

        # What the plane actually knows about this device, not a guess.
        if dev.get("id") != "dev-local":
            details = []
            if dev.get("platform"):
                details.append(str(dev["platform"]))
            details.append(f"Last seen: {dev.get('last_seen_text') or 'Never'}")
            ctk.CTkLabel(
                title_col,
                text=" · ".join(details),
                font=theme.font(10),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(anchor="w", pady=(2, 0))

        # Open button
        open_btn = ctk.CTkButton(
            top_row,
            text="Open",
            font=theme.font(11, "bold"),
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            width=64,
            height=28,
            command=lambda d=dev: store.open_drawer("device", d),
        )
        open_btn.pack(side="right")

        # Token expiry & rotation row
        token_expires_at = dev.get("token_expires_at", 0.0)
        is_expired = dev.get("is_expired", False)
        has_token = dev.get("token_hash", False) or (token_expires_at and token_expires_at > 0)

        if has_token:
            import time
            now_ts = time.time()
            exp_row = ctk.CTkFrame(inner, fg_color="transparent")
            exp_row.pack(fill="x", pady=(10, 2))

            if is_expired or (token_expires_at and now_ts > token_expires_at):
                badge_text = "Token Expired"
                badge_fg = theme.WARNING_LIGHT
                badge_text_col = theme.WARNING
            elif token_expires_at:
                days_left = max(0, int((token_expires_at - now_ts) / 86400))
                hours_left = max(0, int((token_expires_at - now_ts) / 3600))
                badge_text = f"Token: {days_left}d left" if days_left > 1 else f"Token: {hours_left}h left"
                badge_fg = theme.SURFACE_SUBTLE
                badge_text_col = theme.TEXT_SECONDARY
            else:
                badge_text = "Token: Active"
                badge_fg = theme.SURFACE_SUBTLE
                badge_text_col = theme.TEXT_SECONDARY

            ctk.CTkLabel(
                exp_row,
                text=badge_text,
                font=theme.font(10, "bold"),
                fg_color=badge_fg,
                text_color=badge_text_col,
                corner_radius=theme.RADIUS_SM,
                padx=8,
                pady=2,
            ).pack(side="left")

            dev_id = dev.get("id")
            ctk.CTkButton(
                exp_row,
                text="Rotate",
                font=theme.font(10, "bold"),
                fg_color=theme.MAIN_BG,
                hover_color=theme.CARD_BORDER,
                text_color=theme.ACCENT,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
                width=54,
                height=22,
                command=lambda did=dev_id: self._rotate_device_token(did),
            ).pack(side="right")

            if dev_id and dev_id != "dev-local":
                ctk.CTkButton(
                    exp_row,
                    text="Check",
                    font=theme.font(10, "bold"),
                    fg_color=theme.MAIN_BG,
                    hover_color=theme.CARD_BORDER,
                    text_color=theme.TEXT_PRIMARY,
                    border_width=1,
                    border_color=theme.CARD_BORDER,
                    corner_radius=theme.RADIUS_SM,
                    width=54,
                    height=22,
                    command=lambda did=dev_id: self._check_device(did),
                ).pack(side="right", padx=(0, 6))

                ctk.CTkButton(
                    exp_row,
                    text="Rename",
                    font=theme.font(10, "bold"),
                    fg_color=theme.MAIN_BG,
                    hover_color=theme.CARD_BORDER,
                    text_color=theme.TEXT_PRIMARY,
                    border_width=1,
                    border_color=theme.CARD_BORDER,
                    corner_radius=theme.RADIUS_SM,
                    width=62,
                    height=22,
                    command=lambda did=dev_id, cur=dev.get("name", ""):
                        self._rename_device(did, cur),
                ).pack(side="right", padx=(0, 6))

                ctk.CTkButton(
                    exp_row,
                    text="Forget",
                    font=theme.font(10, "bold"),
                    fg_color=theme.MAIN_BG,
                    hover_color=theme.DANGER_LIGHT,
                    text_color=theme.DANGER,
                    border_width=1,
                    border_color=theme.CARD_BORDER,
                    corner_radius=theme.RADIUS_SM,
                    width=58,
                    height=22,
                    command=lambda did=dev_id, n=dev.get("name", "device"):
                        self._forget_device(did, n),
                ).pack(side="right", padx=(0, 6))

        # Capabilities list
        ctk.CTkLabel(
            inner,
            text=f"\n{PRODUCT} can:",
            font=theme.font(11, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(2, 2))

        for cap in dev.get("capabilities", []):
            cap_row = ctk.CTkFrame(inner, fg_color="transparent")
            cap_row.pack(fill="x", pady=1)
            ctk.CTkLabel(
                cap_row,
                text="•",
                font=theme.font(12),
                text_color=theme.TEXT_MUTED,
                width=14,
            ).pack(side="left")
            ctk.CTkLabel(
                cap_row,
                text=cap,
                font=theme.font(11),
                text_color=theme.TEXT_SECONDARY,
            ).pack(side="left")

        # Click card to open drawer
        card.bind("<Button-1>", lambda e, d=dev: store.open_drawer("device", d))
        inner.bind("<Button-1>", lambda e, d=dev: store.open_drawer("device", d))
