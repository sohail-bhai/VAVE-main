"""Free Cloud Brain configuration card & key testers for SettingsPage."""
from __future__ import annotations

import threading
import time

import customtkinter as ctk

from gui import theme, ui_queue
from gui.store import store
import logging

logger = logging.getLogger(__name__)


class SettingsCloudMixin:
    """Renders Free Cloud Brain switches, provider chain, and API key checks."""

    def _render_cloud_card(self):
        from assistant import cloud_brain

        status = cloud_brain.status()
        enabled = bool(status["enabled"])
        labels = [entry["label"] for entry in cloud_brain.PRESETS.values()]
        current = cloud_brain.preset()["label"]

        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=(4, 12))
        wrap_pairs = []

        ctk.CTkLabel(
            card, text="Free Cloud Brain", font=theme.font(14, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(14, 4))
        description = ctk.CTkLabel(
            card,
            text=("Z.AI, Cloudflare Workers AI, NVIDIA NIM, Groq, Google AI Studio, "
                  "Cerebras, Mistral, OpenRouter, SambaNova, GitHub Models and more "
                  "offer zero-cost tiers. Add keys to enable automatic failover and "
                  "local Ollama fallback when quotas pause."),
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            justify="left", anchor="w",
        )
        description.pack(anchor="w", padx=16, pady=(0, 12))
        wrap_pairs.append((description, 40))

        experimental = ctk.CTkLabel(
            card,
            text=("Experimental: cloud vision and the cloud-written plan are "
                  "written and unit-tested but have not made a real call in "
                  "this build. Test them with `python -m assistant.cloud_brain "
                  "--test-vision` and `python -m assistant.cloud_plan \"goal\"`."),
            font=theme.font(10), text_color=theme.WARNING,
            justify="left", anchor="w",
        )
        experimental.pack(anchor="w", padx=16, pady=(0, 12))
        wrap_pairs.append((experimental, 40))

        row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        row.pack(fill="x", padx=14, pady=4)
        inner = ctk.CTkFrame(row, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=10)

        col = ctk.CTkFrame(inner, fg_color="transparent")
        col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(col, text="Use the free cloud brain", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(col, text=status["detail"], font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w", wraplength=380, justify="left").pack(anchor="w", pady=(2, 0))

        ctk.CTkLabel(
            inner,
            text=f"● {status['label']}",
            font=theme.font(11, "bold"),
            text_color=theme.SUCCESS if status["connected"] else theme.TEXT_MUTED,
        ).pack(side="right", padx=(8, 8))

        self.cloud_switch = ctk.CTkSwitch(
            inner, text="", onvalue=True, offvalue=False, command=self._toggle_cloud_brain)
        if enabled:
            self.cloud_switch.select()
        else:
            self.cloud_switch.deselect()
        self.cloud_switch.pack(side="right")

        pick_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        pick_row.pack(fill="x", padx=14, pady=4)
        pick_inner = ctk.CTkFrame(pick_row, fg_color="transparent")
        pick_inner.pack(fill="x", padx=12, pady=10)
        ctk.CTkLabel(pick_inner, text="Provider", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY).pack(side="left")

        self.cloud_provider_menu = ctk.CTkOptionMenu(
            pick_inner, values=labels, width=170, height=30,
            font=theme.font(11), fg_color=theme.CARD_BG, button_color=theme.CARD_BG,
            button_hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
            dropdown_fg_color=theme.CARD_BG, command=self._pick_cloud_provider,
        )
        self.cloud_provider_menu.set(current)
        self.cloud_provider_menu.pack(side="right")

        mode_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        mode_row.pack(fill="x", padx=14, pady=4)
        mode_inner = ctk.CTkFrame(mode_row, fg_color="transparent")
        mode_inner.pack(fill="x", padx=12, pady=10)
        mode_col = ctk.CTkFrame(mode_inner, fg_color="transparent")
        mode_col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(mode_col, text="Routing mode", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        from assistant.config import get_setting
        local_model = str(get_setting("llm_model_fast", "qwen2.5:3b") or "qwen2.5:3b")
        ctk.CTkLabel(
            mode_col,
            text=f"Local fallback: {local_model} (Ollama) · zero-cost guard: {'on' if get_setting('cloud_zero_cost_only', True) else 'off'}",
            font=theme.font(9), text_color=theme.TEXT_MUTED, anchor="w",
        ).pack(anchor="w", pady=(2, 0))
        _mode_labels = {"auto": "Auto (capability + privacy)", "manual": "Manual (provider order)", "local_only": "Local only (Ollama)"}
        self._cloud_mode_map = {label: key for key, label in _mode_labels.items()}
        self.cloud_mode_menu = ctk.CTkOptionMenu(
            mode_inner, values=list(_mode_labels.values()), width=196, height=30,
            font=theme.font(11), fg_color=theme.CARD_BG, button_color=theme.CARD_BG,
            button_hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
            dropdown_fg_color=theme.CARD_BG, command=self._pick_cloud_mode,
        )
        self.cloud_mode_menu.set(_mode_labels.get(cloud_brain.routing_mode(), _mode_labels["auto"]))
        self.cloud_mode_menu.pack(side="right")

        chain_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        chain_row.pack(fill="x", padx=14, pady=4)
        chain_inner = ctk.CTkFrame(chain_row, fg_color="transparent")
        chain_inner.pack(fill="x", padx=12, pady=10)
        ctk.CTkLabel(chain_inner, text="Automatic failover", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        summary = cloud_brain.chain_summary()
        summary_label = ctk.CTkLabel(
            chain_inner,
            text=summary or "Only this provider is set up. Add a second key and it takes over when the first runs out.",
            font=theme.font(10), text_color=theme.TEXT_MUTED,
            justify="left", anchor="w",
        )
        summary_label.pack(anchor="w", pady=(2, 0))
        wrap_pairs.append((summary_label, 90))

        reset_label = ctk.CTkLabel(
            chain_inner,
            text=("Cloudflare and Z.AI track daily limits in UTC; others reset at "
                  "local midnight. Provider-side billing controls still decide hard "
                  "account charges."),
            font=theme.font(9), text_color=theme.TEXT_MUTED,
            justify="left", anchor="w",
        )
        reset_label.pack(anchor="w", pady=(4, 0))
        wrap_pairs.append((reset_label, 90))

        try:
            from assistant import telemetry
            telemetry_line = telemetry.summary_line()
        except Exception:
            telemetry_line = ""
        if telemetry_line:
            telemetry_label = ctk.CTkLabel(
                chain_inner, text=telemetry_line, font=theme.font(10),
                text_color=theme.INFO, anchor="w", justify="left",
            )
            telemetry_label.pack(anchor="w", pady=(4, 0))
            wrap_pairs.append((telemetry_label, 90))

        keys_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        keys_row.pack(fill="x", padx=14, pady=(4, 14))
        keys_inner = ctk.CTkFrame(keys_row, fg_color="transparent")
        keys_inner.pack(fill="x", padx=12, pady=10)
        heading = ctk.CTkFrame(keys_inner, fg_color="transparent")
        heading.pack(fill="x")
        ctk.CTkLabel(
            heading, text="API keys", font=theme.font(12, "bold"),
            text_color=theme.TEXT_PRIMARY, anchor="w",
        ).pack(side="left")
        self._cloud_test_all_button = ctk.CTkButton(
            heading, text="Test all", font=theme.font(10),
            fg_color=theme.CARD_BG, hover_color=theme.SIDEBAR_HOVER,
            text_color=theme.TEXT_PRIMARY, border_width=1,
            border_color=theme.CARD_BORDER, corner_radius=8,
            width=74, height=26, command=self._test_all_cloud_keys,
        )
        self._cloud_test_all_button.pack(side="right")

        stored = cloud_brain.keys()
        expanded = getattr(self, "_show_all_cloud", None)
        if expanded is None:
            expanded = not stored
        self._show_all_cloud = expanded
        if stored:
            ctk.CTkButton(
                heading,
                text="Show fewer" if expanded else f"Show all {len(cloud_brain.PRESETS) - 1}",
                font=theme.font(10), fg_color=theme.CARD_BG,
                hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
                border_width=1, border_color=theme.CARD_BORDER,
                corner_radius=8, width=96, height=26,
                command=self._toggle_cloud_rows,
            ).pack(side="right", padx=(0, 6))

        intro = ctk.CTkLabel(
            keys_inner,
            text=("One key per provider. Save puts it in config.local.json; "
                  "Test sends one real request to that provider and says what "
                  "came back. A key its provider refuses is skipped until you "
                  "replace it. Get key opens that provider's signup page."),
            font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left",
        )
        intro.pack(anchor="w", pady=(2, 6))
        wrap_pairs.append((intro, 72))

        self._cloud_key_entries = {}
        self._cloud_key_labels = {}
        self._cloud_test_buttons = {}
        self._cloud_remove_buttons = {}
        self._cloud_vision_buttons = {}
        visible = [n for n in cloud_brain.PRESETS
                   if expanded or n == "custom" or stored.get(n)]
        for name in visible:
            entry = cloud_brain.PRESETS[name]
            saved = bool(stored.get(name))
            line = ctk.CTkFrame(keys_inner, fg_color="transparent")
            line.pack(fill="x", pady=(6, 0))

            head = ctk.CTkFrame(line, fg_color="transparent")
            head.pack(fill="x")
            ctk.CTkLabel(
                head, text=entry["label"], font=theme.font(11, "bold"),
                text_color=theme.TEXT_PRIMARY, anchor="w", width=112,
            ).pack(side="left")
            hint, colour = self._cloud_row_notes(cloud_brain, name)
            status_label = ctk.CTkLabel(
                head, text=hint, font=theme.font(10), text_color=colour,
                anchor="w", justify="left",
            )
            status_label.pack(side="left", fill="x", expand=True, padx=(6, 0))
            wrap_pairs.append((status_label, 210))
            if entry.get("key_url"):
                ctk.CTkButton(
                    head, text="Get key ↗", font=theme.font(10),
                    fg_color="transparent", hover_color=theme.SIDEBAR_HOVER,
                    text_color=theme.INFO, width=62, height=22,
                    command=lambda url=entry["key_url"]: self._open_key_page(url),
                ).pack(side="right")
            if name != "custom":
                disabled_set = {
                    str(x).strip().lower()
                    for x in (get_setting("cloud_disabled_providers", []) or ())
                }
                is_on = name not in disabled_set
                ctk.CTkButton(
                    head, text="On" if is_on else "Off", font=theme.font(9),
                    fg_color=theme.CARD_BG, hover_color=theme.SIDEBAR_HOVER,
                    text_color=theme.SUCCESS if is_on else theme.TEXT_MUTED,
                    border_width=1, border_color=theme.CARD_BORDER,
                    corner_radius=6, width=38, height=22,
                    command=lambda p=name: self._toggle_cloud_provider(p),
                ).pack(side="right", padx=(0, 6))

            if name == "custom":
                placeholder = "Paste a key (only if this endpoint needs one)"
            else:
                placeholder = (
                    "Paste a new key to replace the saved one"
                    if saved else f"Paste your {entry['label']} key")

            entry_row = ctk.CTkFrame(line, fg_color="transparent")
            entry_row.pack(fill="x", pady=(3, 0))
            field = ctk.CTkEntry(
                entry_row, show="•", placeholder_text=placeholder,
                font=theme.font(11), fg_color=theme.CARD_BG,
                border_color=theme.CARD_BORDER, corner_radius=8, height=28,
            )
            field.pack(side="left", fill="x", expand=True)
            field.bind("<Return>", lambda _event, p=name: self._save_cloud_key(p))
            ctk.CTkButton(
                entry_row, text="Save", font=theme.font(10), fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER, text_color=theme.ON_ACCENT,
                corner_radius=8, width=54, height=28,
                command=lambda p=name: self._save_cloud_key(p),
            ).pack(side="left", padx=(6, 0))
            test_button = ctk.CTkButton(
                entry_row, text="Test", font=theme.font(10), fg_color=theme.CARD_BG,
                hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
                border_width=1, border_color=theme.CARD_BORDER, corner_radius=8,
                width=54, height=28,
                command=lambda p=name: self._test_cloud_key(p),
            )
            test_button.pack(side="left", padx=(6, 0))
            if entry.get("vision_model"):
                vision_button = ctk.CTkButton(
                    entry_row, text="Vision", font=theme.font(10),
                    fg_color=theme.CARD_BG, hover_color=theme.SIDEBAR_HOVER,
                    text_color=theme.TEXT_PRIMARY, text_color_disabled=theme.TEXT_MUTED,
                    border_width=1, border_color=theme.CARD_BORDER,
                    corner_radius=8, width=60, height=28,
                    state="normal" if saved else "disabled",
                    command=lambda p=name: self._test_cloud_vision(p),
                )
                vision_button.pack(side="left", padx=(6, 0))
                self._cloud_vision_buttons[name] = vision_button
            remove_button = ctk.CTkButton(
                entry_row, text="Remove", font=theme.font(10),
                fg_color=theme.CARD_BG, hover_color=theme.DANGER_LIGHT,
                text_color=theme.DANGER, text_color_disabled=theme.TEXT_MUTED,
                border_width=1, border_color=theme.CARD_BORDER,
                corner_radius=8, width=64, height=28,
                state="normal" if saved else "disabled",
                command=lambda p=name: self._clear_cloud_key(p),
            )
            remove_button.pack(side="left", padx=(6, 0))

            self._cloud_key_entries[name] = field
            self._cloud_key_labels[name] = status_label
            self._cloud_test_buttons[name] = test_button
            self._cloud_remove_buttons[name] = remove_button

            if name == "cloudflare":
                acct_row = ctk.CTkFrame(line, fg_color="transparent")
                acct_row.pack(fill="x", pady=(4, 0))
                current_acct = str(get_setting("cloudflare_account_id", "") or "").strip()
                acct_field = ctk.CTkEntry(
                    acct_row,
                    placeholder_text=(
                        f"Account ID saved ({current_acct[:6]}…{current_acct[-4:]})"
                        if len(current_acct) == 32 else
                        "Cloudflare Account ID (32-char hex)"),
                    font=theme.font(10), fg_color=theme.CARD_BG,
                    border_color=theme.CARD_BORDER, corner_radius=8, height=26,
                )
                acct_field.pack(side="left", fill="x", expand=True)
                self._cf_account_entry = acct_field
                ctk.CTkButton(
                    acct_row, text="Save ID", font=theme.font(10),
                    fg_color=theme.CARD_BG, hover_color=theme.SIDEBAR_HOVER,
                    text_color=theme.TEXT_PRIMARY, border_width=1,
                    border_color=theme.CARD_BORDER, corner_radius=8,
                    width=64, height=26,
                    command=self._save_cloudflare_account_id,
                ).pack(side="left", padx=(6, 0))

        self._bind_card_wrap(card, wrap_pairs)

    def _toggle_cloud_brain(self):
        from assistant import cloud_brain
        from assistant.config import update_setting

        on = bool(self.cloud_switch.get())
        if not on and cloud_brain.legacy_active():
            update_setting("cloud_provider", "featherless")
        update_setting("cloud_brain_enabled", on)
        if not on:
            update_setting("featherless_enabled", False)
        if on and not cloud_brain.api_key():
            store.add_system_log("The free cloud brain needs a key before it can be used", "waiting")
        elif on:
            store.add_system_log(f"Cloud brain: {cloud_brain.status()['detail']}", "completed")
        else:
            store.add_system_log("Thinking on this computer", "completed")
        self._render_content()

    def _pick_cloud_provider(self, choice):
        from assistant import cloud_brain
        from assistant.config import update_setting

        for name, entry in cloud_brain.PRESETS.items():
            if entry["label"] == choice:
                update_setting("cloud_provider", name)
                update_setting("featherless_enabled", False)
                break
        store.add_system_log(f"Cloud brain provider set to {choice}", "completed")
        self._render_content()

    def _pick_cloud_mode(self, choice):
        from assistant.config import update_setting
        mode = getattr(self, "_cloud_mode_map", {}).get(choice, "auto")
        update_setting("cloud_routing_mode", mode)
        store.add_system_log(f"Cloud routing mode set to {mode}", "completed")
        self._render_content()

    def _toggle_cloud_provider(self, provider):
        from assistant.config import get_setting, update_setting
        current = [
            str(x).strip().lower()
            for x in (get_setting("cloud_disabled_providers", []) or ())
            if str(x or "").strip()
        ]
        if provider in current:
            current = [x for x in current if x != provider]
            store.add_system_log(f"Enabled cloud provider {provider}", "completed")
        else:
            current.append(provider)
            store.add_system_log(f"Disabled cloud provider {provider}", "completed")
        update_setting("cloud_disabled_providers", sorted(set(current)))
        self._render_content()

    def _save_cloudflare_account_id(self):
        from assistant.config import update_setting
        field = getattr(self, "_cf_account_entry", None)
        if field is None:
            return
        value = str(field.get() or "").strip()
        try:
            update_setting("cloudflare_account_id", value)
        except ValueError as error:
            self._cloud_status("cloudflare", str(error), theme.DANGER)
            return
        store.add_system_log("Saved Cloudflare Account ID", "completed")
        self._render_content()

    def _bind_card_wrap(self, card, pairs):
        labels = [(label, pad) for label, pad in pairs if label is not None]

        def resize(_event=None):
            try:
                from customtkinter import ScalingTracker
                factor = ScalingTracker.get_widget_scaling(card) or 1.0
            except Exception:
                factor = 1.0
            width = card.winfo_width() / factor
            for label, pad in labels:
                try:
                    label.configure(wraplength=max(220, width - pad))
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)

        card.bind("<Configure>", resize)

    def _cloud_row_notes(self, cloud_brain, name):
        from assistant.config import get_setting
        from gui.pages.settings_page import _ago

        key = cloud_brain.keys().get(name, "")
        if not key:
            if name == "custom":
                return "optional - set cloud_base_url", theme.TEXT_MUTED
            if name == "cloudflare":
                return "NOT_CONFIGURED · needs token + 32-char Account ID", theme.TEXT_MUTED
            return "NOT_CONFIGURED · no key saved", theme.TEXT_MUTED

        hinfo = cloud_brain.provider_health(name)
        health = hinfo["health"]
        hint = cloud_brain.key_hint(name)
        parts = [f"key {hint}".strip(), health]
        if health == "AUTH_FAILED":
            code = hinfo.get("last_error_code") or "401"
            parts.append(f"rejected ({code}) - replace key")
            return " · ".join(parts), theme.DANGER
        if health in ("TEMPORARILY_UNAVAILABLE", "MODEL_UNAVAILABLE", "QUOTA_EXHAUSTED"):
            if hinfo.get("last_error_reason"):
                parts.append(hinfo["last_error_reason"][:80])
            colour = theme.DANGER if health == "QUOTA_EXHAUSTED" else theme.WARNING
        else:
            colour = (
                theme.TEXT_MUTED if health in ("DISABLED", "UNVERIFIED", "NOT_CONFIGURED")
                else theme.WARNING if health == "RATE_LIMITED"
                else theme.SUCCESS
            )

        limit = cloud_brain.daily_limit(name)
        metrics = cloud_brain.provider_metrics(name)
        used = metrics["requests"]
        if limit > 0 and used < limit and health not in ("QUOTA_EXHAUSTED", "DISABLED"):
            parts.append(f"{used}/{limit} ({metrics['reset_tz']})")
        tok = metrics["input_tokens"] + metrics["output_tokens"]
        if tok > 0:
            parts.append(f"{tok} tok ({metrics['usage_source']})")
        if name == "cloudflare" and metrics.get("local_neuron_budget"):
            parts.append(f"{metrics['neurons_used']:.0f}/{metrics['local_neuron_budget']:.0f}N")
        if metrics.get("avg_latency_ms"):
            parts.append(f"{metrics['avg_latency_ms']:.0f}ms")
        if cloud_brain.PRESETS.get(name, {}).get("privacy") == "trial_may_improve_models":
            parts.append("no private data")
        check = cloud_brain.last_check(name)
        if check and check.get("at") and not check.get("vision"):
            parts.append(f"checked {_ago(check.get('at'))}")
        return " · ".join(parts), colour

    def _open_key_page(self, url):
        import webbrowser
        try:
            webbrowser.open(url)
        except Exception as error:
            store.add_system_log(f"Could not open the key page: {error}", "failed")

    def _toggle_cloud_rows(self):
        self._show_all_cloud = not bool(getattr(self, "_show_all_cloud", True))
        self._render_content()

    def _cloud_status(self, provider, text, colour):
        label = getattr(self, "_cloud_key_labels", {}).get(provider)
        try:
            label.configure(text=text, text_color=colour)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _test_button(self, provider, text, state):
        button = getattr(self, "_cloud_test_buttons", {}).get(provider)
        try:
            button.configure(text=text, state=state)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _save_cloud_key(self, provider):
        from assistant import cloud_brain
        from assistant.config import update_setting

        field = getattr(self, "_cloud_key_entries", {}).get(provider)
        if field is None:
            return
        key = str(field.get() or "").strip()
        if not key:
            self._cloud_status(provider, "Type or paste a key first", theme.WARNING)
            return
        other = cloud_brain.duplicate_of(provider, key)
        if other:
            self._cloud_status(
                provider,
                f"That key is already saved for {cloud_brain.preset(other)['label']}. One key per provider.",
                theme.WARNING)
            return
        if provider == "featherless" and cloud_brain.legacy_active():
            update_setting("cloud_provider", "featherless")
            update_setting("featherless_enabled", False)
        cloud_brain.set_key(provider, key)
        backups = cloud_brain.status()["backups"]
        store.add_system_log(
            f"Saved your {cloud_brain.preset(provider)['label']} key"
            + (f" - {backups} backup(s) on standby" if backups else ""),
            "completed")
        self._render_content()

    def _test_cloud_key(self, provider, vision=False):
        from assistant import cloud_brain

        if getattr(self, "_cloud_busy", False):
            return
        self._cloud_busy = True
        self._test_button(provider, "Testing", "disabled")
        self._cloud_status(
            provider,
            "Sending one picture..." if vision else "Sending one request...",
            theme.TEXT_MUTED)

        def work():
            check = cloud_brain.test_vision if vision else cloud_brain.test_provider
            try:
                result = check(provider)
            except Exception as error:
                result = {"ok": False, "label": provider, "vision": vision,
                          "detail": f"The check itself failed: {error}"}
            ui_queue.post_to(self, lambda: self._show_cloud_test(provider, result))
            ui_queue.post_to(self, self._cloud_test_finished)

        threading.Thread(target=work, daemon=True, name=f"vave-cloud-test-{provider}").start()

    def _test_cloud_vision(self, provider):
        self._test_cloud_key(provider, vision=True)

    def _test_all_cloud_keys(self):
        from assistant import cloud_brain

        if getattr(self, "_cloud_busy", False):
            return
        names = [n for n in cloud_brain.PRESETS if cloud_brain.keys().get(n)]
        if not names:
            store.add_system_log("Save a key before testing the chain", "waiting")
            return
        self._cloud_busy = True
        try:
            self._cloud_test_all_button.configure(state="disabled", text="Testing")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        for name in names:
            self._test_button(name, "Testing", "disabled")

        def work():
            passed = 0
            for name in names:
                try:
                    result = cloud_brain.test_provider(name)
                except Exception as error:
                    result = {"ok": False, "label": name,
                              "detail": f"The check itself failed: {error}"}
                passed += 1 if result.get("ok") else 0
                ui_queue.post_to(
                    self, lambda r=result, n=name: self._show_cloud_test(n, r))
            ui_queue.post_to(self, lambda: self._cloud_tests_done(len(names), passed))

        threading.Thread(target=work, daemon=True, name="vave-cloud-test-all").start()

    def _cloud_tests_done(self, total, passed):
        self._cloud_busy = False
        try:
            self._cloud_test_all_button.configure(state="normal", text="Test all")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        store.add_system_log(
            f"Key check: {passed}/{total} connected",
            "completed" if passed == total else "failed")
        self._render_content()

    def _cloud_test_finished(self):
        self._cloud_busy = False
        self._render_content()

    def _show_cloud_test(self, provider, result):
        self._test_button(provider, "Test", "normal")
        ok = bool(result.get("ok"))
        detail = str(result.get("detail") or "no answer")
        seconds = result.get("seconds") or 0
        if ok:
            detail = f"OK in {seconds}s - {detail}"
        elif seconds:
            detail = f"{detail} (after {seconds}s)"
        self._cloud_status(provider, detail, theme.SUCCESS if ok else theme.DANGER)
        kind = "vision check" if result.get("vision") else "key test"
        store.add_system_log(
            f"{result.get('label', provider)} {kind}: "
            f"{'connected' if ok else detail}",
            "completed" if ok else "failed")

    def _clear_cloud_key(self, provider):
        from assistant import cloud_brain
        from assistant.config import update_setting

        asked = getattr(self, "_confirm_remove", {}).get(provider)
        if not asked or time.time() - asked > 6:
            self._confirm_remove = getattr(self, "_confirm_remove", {})
            self._confirm_remove[provider] = time.time()
            self._cloud_status(
                provider, "Press Remove again to delete this key", theme.WARNING)
            button = getattr(self, "_cloud_remove_buttons", {}).get(provider)
            try:
                button.configure(text="Confirm")
                self.after(6000, lambda p=provider: self._reset_remove(p))
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            return

        self._confirm_remove.pop(provider, None)
        cloud_brain.set_key(provider, "")
        if provider == "featherless":
            update_setting("featherless_api_key", "")
            update_setting("featherless_enabled", False)
        if not cloud_brain.keys():
            update_setting("cloud_brain_enabled", False)
        store.add_system_log(
            f"Removed your {cloud_brain.preset(provider)['label']} key", "completed")
        self._render_content()

    def _reset_remove(self, provider):
        asked = getattr(self, "_confirm_remove", {}).get(provider)
        if asked and time.time() - asked <= 6:
            return
        getattr(self, "_confirm_remove", {}).pop(provider, None)
        button = getattr(self, "_cloud_remove_buttons", {}).get(provider)
        try:
            button.configure(text="Remove")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
