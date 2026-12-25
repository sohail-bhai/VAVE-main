"""First-run setup wizard.

One screen-flow on a fresh install that gets the user to a working VAVE:
find Ollama and its model, choose local vs online speech (with a real
option to install faster-whisper here), then a live "say this" test with a
green tick. Runs once; `setup_complete` in config.json marks it done, and
dismissing it counts as done so it never nags.

The check/install logic lives in module-level functions so the tests can
exercise the decisions without building a Tk window.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import json
import threading
import urllib.error
import urllib.request

import customtkinter as ctk

from assistant.config import get_setting, update_setting
from gui import theme, ui_queue
import logging

logger = logging.getLogger(__name__)


def needs_setup() -> bool:
    """Whether the first-run wizard should appear at startup."""
    return not bool(get_setting("setup_complete", False))


def check_brain(timeout: float = 2.0) -> dict:
    """Reach Ollama and check the configured model is pulled.

    Returns {"ok": bool, "detail": str, "model": str}.
    """
    base = str(get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
    model = str(get_setting("llm_model", "qwen2.5:3b"))
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=timeout) as r:
            payload = json.loads(r.read().decode("utf-8"))
    except Exception as error:
        return {"ok": False, "detail": f"Ollama not reachable at {base}: {error}",
                "model": model, "reachable": False}
    names = [m.get("name", "") for m in payload.get("models", [])]
    if model in names or any(n.startswith(model + ":") for n in names):
        return {"ok": True, "detail": f"{model} is ready", "model": model,
                "reachable": True}
    return {"ok": False, "detail": f"{model} is not pulled yet",
            "model": model, "reachable": True}


def delete_model(model: str) -> bool:
    """Delete a pulled model from Ollama's store, honestly.

    One DELETE to /api/delete. A refused or failed delete is reported as
    one, never as silent success - the user just told VAVE to free disk
    space and a lie here hides gigabytes.
    """
    base = str(get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
    body = json.dumps({"name": model}).encode("utf-8")
    try:
        request = urllib.request.Request(
            f"{base}/api/delete", data=body, method="DELETE",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status == 200
    except urllib.error.HTTPError:
        return False
    except Exception:
        return False


def pull_model(model: str, progress=None) -> bool:
    """Pull a model through Ollama's streaming API. progress(text) updates."""
    base = str(get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
    body = json.dumps({"name": model, "stream": True}).encode("utf-8")
    try:
        request = urllib.request.Request(
            f"{base}/api/pull", data=body,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=3600) as response:
            for line in response:
                try:
                    chunk = json.loads(line.decode("utf-8"))
                except ValueError:
                    continue
                if chunk.get("error"):
                    if progress:
                        progress(f"Pull failed: {chunk['error']}")
                    return False
                status = chunk.get("status")
                if status and progress:
                    done = chunk.get("completed")
                    if done:
                        progress(f"{status}")
                    else:
                        progress(status)
        return True
    except Exception as error:
        if progress:
            progress(f"Pull failed: {error}")
        return False


def speech_choices() -> dict:
    """What the speech page can offer right now."""
    from assistant.speech import active_engine
    engine = active_engine()
    return {
        "engine": engine,
        "local_available": engine == "whisper",
        "local_label": "Local (private, offline)",
        "online_label": "Google (online - your audio leaves this machine)",
    }


def cloud_choices() -> list:
    """Providers worth offering on a first run, in the order they are tried.

    `custom` is left out: a private endpoint needs a base URL and a model
    name, which is a Settings job, not a two-minute wizard.
    """
    from assistant.cloud_brain import PRESETS
    rows = []
    for name, entry in PRESETS.items():
        if name == "custom":
            continue
        rows.append({"provider": name, "label": entry["label"],
                     "note": entry.get("note", "")})
    return rows


def save_cloud_key(provider: str, key: str) -> tuple:
    """Store one optional free-tier key. Returns (ok, message).

    Storing a key is not switching the cloud brain on: the wizard does not
    decide where requests go. One key now means the Settings card has
    something real to test later.
    """
    from assistant import cloud_brain
    value = str(key or "").strip()
    if not value:
        return False, "Paste a key first, or leave this step as it is."
    name = str(provider or "").strip().lower()
    entry = cloud_brain.PRESETS.get(name)
    if not entry:
        return False, "Choose a provider first."
    duplicate = cloud_brain.duplicate_of(name, value)
    if duplicate:
        return False, (f"That key is already saved for {duplicate}. "
                       "One key, one provider.")
    if not cloud_brain.set_key(name, value):
        return False, "That provider could not be saved."
    return True, (f"Saved the {entry['label']} key. {PRODUCT} uses it only when "
                  "the online brain is switched on in Settings.")


def check_cloud_key(provider: str) -> tuple:
    """One real request to the provider just saved. Returns (ok, message).

    The same check the Settings card runs, called here so a key that was
    pasted wrong is discovered now instead of on the first real request.
    """
    from assistant import cloud_brain
    result = cloud_brain.test_provider(provider)
    return bool(result.get("ok")), str(result.get("detail") or "")


def choose_speech(engine: str) -> None:
    """Persist the speech choice. `local` prefers faster-whisper, `google`."""
    if engine == "local":
        update_setting("stt_engine", "auto")
    else:
        update_setting("stt_engine", "google")


def install_local_speech(progress=None) -> bool:
    """Install faster-whisper with the running interpreter. progress(text)."""
    import subprocess
    import sys
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "pip", "install", "faster-whisper"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        # A pip that waits on a network prompt would otherwise keep this
        # window (and the caller's thread) busy forever. The line loop also
        # blocks, so the deadline is checked there, not only in wait().
        import time
        deadline = time.monotonic() + 900
        for line in process.stdout or []:
            line = line.strip()
            if line and progress:
                progress(line[:120])
            if time.monotonic() > deadline:
                process.kill()
                if progress:
                    progress("Install ran longer than 15 minutes; stopped it.")
                return False
        return process.wait() == 0
    except Exception as error:
        if progress:
            progress(f"Install failed: {error}")
        return False


def run_live_test(text: str, timeout: float = 120.0) -> dict:
    """Send one harmless prompt straight to the configured model.

    Deliberately does not go through the shared event bus (the dashboard
    already consumes it) or execute tools: this proves the brain answers,
    which is what a first run needs to see.
    """
    from assistant.ai_brain import query_local_llm_chat
    model = str(get_setting("llm_model", "qwen2.5:3b"))
    try:
        reply = query_local_llm_chat(
            [{"role": "user", "content": text}], model=model, tools=False,
            timeout=timeout)
        content = reply.get("content") if isinstance(reply, dict) else reply
        if isinstance(content, str) and content.strip():
            # Words, or it did not pass: raw tool syntax is a working model
            # acting out a call, not an answer a first run can show.
            from assistant.agent_tools import strip_tool_syntax
            words = strip_tool_syntax(content).strip()
            if words:
                return {"ok": True, "detail": words[:200]}
            return {"ok": False,
                    "detail": "The model answered with tool syntax, not words."}
        return {"ok": False, "detail": "The model returned nothing."}
    except Exception as error:
        return {"ok": False, "detail": f"Model call failed: {error}"}


def check_microphone(timeout: float = 6.0) -> dict:
    """Record one short utterance through the active engine and hear it back.

    The wizard can prove the brain and speech install without ever touching
    a microphone; this step is the one that cannot be faked, so it comes
    with an honest failure: whatever the engine could not hear is reported
    as not heard, never guessed.

    Returns {"ok": bool, "heard": str, "detail": str}.
    """
    from assistant import speech
    try:
        heard = speech.listen(timeout=timeout, max_phrase_time=timeout,
                              pause_seconds=1.5)
    except Exception as error:
        return {"ok": False, "heard": "",
                "detail": f"Microphone error: {error}"}
    heard = str(heard or "").strip()
    if heard:
        return {"ok": True, "heard": heard,
                "detail": f"Heard: \u201c{heard[:80]}\u201d"}
    return {"ok": False, "heard": "",
            "detail": ("Did not hear anything. Speak during the check, and "
                       "make sure the right microphone is the Windows "
                       "default input.")}


def finish_setup() -> None:
    """Mark setup done so the wizard never shows again."""
    update_setting("setup_complete", True)


class SetupWizard(ctk.CTkToplevel):
    """Modal, five-step setup. Steps may be skipped; nothing blocks."""

    # Index of the last step in the list _render walks; bump together.
    _LAST_STEP = 5

    def __init__(self, parent):
        super().__init__(parent)
        self.title(f"Welcome to {PRODUCT}")
        self.geometry("560x460")
        self.resizable(False, False)
        self.configure(fg_color=theme.CARD_BG)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._skip)

        self._step = 0
        self._body = ctk.CTkFrame(self, fg_color="transparent")
        self._body.pack(fill="both", expand=True, padx=24, pady=16)
        self._footer = ctk.CTkFrame(self, fg_color="transparent")
        self._footer.pack(fill="x", padx=24, pady=(0, 16))

        self._status = ctk.CTkLabel(self._footer, text="", font=theme.font(11),
                                    text_color=theme.TEXT_MUTED,
                                    justify="left", wraplength=480)
        self._status.pack(side="left", fill="x", expand=True)
        self._back = ctk.CTkButton(self._footer, text="Back", width=80,
                                   command=self._back,
                                   fg_color=theme.CARD_BG,
                                   border_width=1,
                                   border_color=theme.CARD_BORDER)
        self._back.pack(side="right", padx=(8, 0))
        self._next = ctk.CTkButton(self._footer, text="Next", width=110,
                                   command=self._advance)
        self._next.pack(side="right")
        self._render()

    @staticmethod
    def _alive(*widgets):
        """Whether every widget still exists.

        A check finishes after the user may already have pressed Next; the
        step's widgets are gone then, and configuring one raises TclError.
        The answer is simply dropped, not reported as an error.
        """
        try:
            return all(widget is not None and widget.winfo_exists()
                       for widget in widgets)
        except Exception:
            return False

    # ---- step rendering -------------------------------------------------
    def _render(self):
        for child in self._body.winfo_children():
            child.destroy()
        title, body = [
            self._step_welcome,
            self._step_brain,
            self._step_speech,
            self._step_cloud,
            self._step_microphone,
            self._step_test,
        ][self._step]()
        ctk.CTkLabel(self._body, text=title,
                     font=theme.font(17, "bold")).pack(anchor="w", pady=(0, 10))
        body.pack(fill="both", expand=True)
        self._back.configure(state="normal" if self._step else "disabled")
        self._next.configure(
            text="Finish" if self._step == self._LAST_STEP else "Next")
        self._advance_running = False

    def _step_welcome(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        ctk.CTkLabel(
            frame,
            text=(f"{PRODUCT} is your local-first AI assistant. Three things make it\n"
                  "work: a model on this computer, a microphone, and a moment\n"
                  "to test them. This takes about two minutes."),
            font=theme.font(12), justify="left", wraplength=480,
        ).pack(anchor="w")
        ctk.CTkLabel(
            frame,
            text=("Everything here can also be changed later in Settings.\n"
                  "Nothing is sent anywhere without saying so."),
            font=theme.font(11), text_color=theme.TEXT_MUTED, justify="left",
        ).pack(anchor="w", pady=(12, 0))
        ctk.CTkLabel(
            frame,
            text=("Two keys to know from day one:\n"
                  "· Push-to-talk: press Ctrl+Alt+Space from any app and "
                  "say one command.\n"
                  "· Make it stop talking: Ctrl+Shift+Space interrupts "
                  "speech instantly."),
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            justify="left",
        ).pack(anchor="w", pady=(12, 0))
        return f"Welcome to {PRODUCT}", frame

    def _step_brain(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        self._brain_status = ctk.CTkLabel(frame, text="Checking...",
                                          font=theme.font(12), anchor="w",
                                          justify="left", wraplength=480)
        self._brain_status.pack(anchor="w")
        # A reachable Ollama with no model pulled is the one failure the
        # wizard can fix itself, so the fix gets its own button and a
        # progress line instead of sending the user to a terminal.
        self._pull_row = ctk.CTkFrame(frame, fg_color="transparent")
        self._pull_button = ctk.CTkButton(
            self._pull_row, width=180, command=self._pull_model_async)
        self._pull_button.pack(side="left", pady=8)
        self._pull_status = ctk.CTkLabel(self._pull_row, text="",
                                         font=theme.font(11), anchor="w",
                                         justify="left", wraplength=280,
                                         text_color=theme.TEXT_MUTED)
        self._pull_status.pack(side="left", padx=(12, 0), fill="x", expand=True)
        ctk.CTkButton(frame, text="Try again", width=110,
                      command=self._check_brain_async).pack(anchor="w", pady=8)
        threading.Thread(target=self._check_brain_sync,
                         daemon=True).start()
        return "1. Your local brain (Ollama)", frame

    def _check_brain_sync(self):
        result = check_brain()
        ui_queue.post_to(self, lambda: self._show_brain_result(result))

    def _check_brain_async(self):
        self._brain_status.configure(text="Checking...")
        threading.Thread(target=self._check_brain_sync, daemon=True).start()

    def _show_brain_result(self, result):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self._alive(getattr(self, "_brain_status", None)):
            return
        if result["ok"]:
            self._pull_row.pack_forget()
            self._brain_status.configure(
                text=f"✔  {result['detail']}",
                text_color=theme.SUCCESS if hasattr(theme, "SUCCESS")
                else "#3fb950")
        elif result.get("reachable"):
            # Ollama runs; only the model is missing. One click pulls it.
            self._brain_status.configure(
                text=("✖  " + result["detail"] +
                      "\nPull it here - no terminal needed."),
                text_color=theme.WARNING if hasattr(theme, "WARNING")
                else "#d29922")
            self._pull_button.configure(
                text=f"Pull {result['model']}")
            self._pull_row.pack(anchor="w", fill="x",
                                before=self._brain_status)
        else:
            self._pull_row.pack_forget()
            self._brain_status.configure(
                text=("✖  " + result["detail"] +
                      "\nStart Ollama, then press Try again. You can also "
                      "skip and configure later."),
                text_color=theme.WARNING if hasattr(theme, "WARNING")
                else "#d29922")

    def _pull_model_async(self):
        self._pull_button.configure(state="disabled")
        threading.Thread(target=self._pull_model_sync, daemon=True).start()

    def _pull_model_sync(self):
        ok = pull_model(str(get_setting("llm_model", "qwen2.5:3b")),
                        progress=lambda t: ui_queue.post_to(
                            self, lambda: self._pull_progress(t)))
        ui_queue.post_to(self, lambda: self._pull_done(ok))

    def _pull_progress(self, text):
        try:
            if self.winfo_exists():
                self._pull_status.configure(text=str(text)[:80])
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _pull_done(self, ok):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self._alive(getattr(self, "_pull_button", None),
                           getattr(self, "_pull_status", None)):
            return
        self._pull_button.configure(state="normal")
        if ok:
            self._pull_status.configure("")
            self._check_brain_async()
        else:
            self._pull_status.configure(
                text="Pull failed - check Ollama is running, then retry.",
                text_color=theme.WARNING if hasattr(theme, "WARNING")
                else "#d29922")

    def _step_speech(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        choices = speech_choices()
        self._speech_status = ctk.CTkLabel(frame, text="", font=theme.font(12),
                                           anchor="w", justify="left",
                                           wraplength=480)
        self._speech_status.pack(anchor="w")
        if choices["local_available"]:
            self._speech_status.configure(
                text="✔  Local speech is installed and will be used. "
                     "Audio never leaves this machine.")
            button = ctk.CTkButton(frame, text="Reinstall local speech",
                                   width=180,
                                   command=lambda: self._install_speech_async())
        else:
            self._speech_status.configure(
                text="Local speech (faster-whisper) is not installed. Without "
                     "it, voice recognition uses Google online and your audio "
                     "leaves this machine.")
            button = ctk.CTkButton(frame, text="Install local speech",
                                   width=180,
                                   command=lambda: self._install_speech_async())
        button.pack(anchor="w", pady=8)
        use_google = ctk.CTkButton(
            frame, text="Use Google for now", width=180,
            fg_color=theme.CARD_BG, border_width=1,
            border_color=theme.CARD_BORDER,
            command=lambda: self._choose_google())
        use_google.pack(anchor="w")
        return "2. Speech recognition", frame

    def _install_speech_async(self):
        self._speech_status.configure(text="Installing faster-whisper...")
        threading.Thread(target=self._install_speech_sync,
                         daemon=True).start()

    def _install_speech_sync(self):
        ok = install_local_speech(progress=lambda t: ui_queue.post_to(
            self, lambda: self._speech_progress(t)))
        ui_queue.post_to(self, lambda: self._speech_installed(ok))

    def _speech_progress(self, text):
        try:
            if self.winfo_exists():
                self._speech_status.configure(text=f"Installing... {text}")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _speech_installed(self, ok):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self._alive(getattr(self, "_speech_status", None)):
            return
        if ok:
            from assistant import speech
            speech.reset_engine_cache() if hasattr(speech, "reset_engine_cache") else None
            choices = speech_choices()
            if choices["local_available"]:
                self._speech_status.configure(
                    text="✔  Local speech installed. Audio stays on this "
                         "machine.")
            else:
                self._speech_status.configure(
                    text=f"Installed, but not detected yet - restart {PRODUCT} to "
                         "use it.")
        else:
            self._speech_status.configure(
                text="Install failed. You can continue with Google for now "
                     "and install later.")

    def _choose_google(self):
        choose_speech("google")
        self._speech_status.configure(
            text="Google will be used for voice input (online). You can "
                 "switch to local later in Settings.")

    def _step_cloud(self):
        """Optional: one free hosted key, so a weak local model is not the end.

        Skippable and empty by default: this step must not make a local-first
        product feel like it is asking for an account.
        """
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        ctk.CTkLabel(
            frame,
            text=(f"{PRODUCT} works fully offline. A free hosted provider is a "
                  "backup for hard questions and for a small local model. "
                  "Skip this and nothing changes."),
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left", wraplength=480,
        ).pack(anchor="w")

        self._cloud_rows = cloud_choices()
        # label -> provider, so a provider whose label changes cannot move
        # the wrong key into the wrong row.
        self._cloud_by_label = {row["label"]: row["provider"]
                                for row in self._cloud_rows}
        labels = ["None - stay fully local"] + [
            row["label"] for row in self._cloud_rows]
        self._cloud_pick = ctk.CTkOptionMenu(
            frame, values=labels, width=260,
            command=lambda _choice: self._cloud_choice_changed())
        self._cloud_pick.set(labels[0])
        self._cloud_pick.pack(anchor="w", pady=(10, 6))

        self._cloud_note = ctk.CTkLabel(
            frame, text="", font=theme.font(10),
            text_color=theme.TEXT_MUTED, anchor="w", justify="left",
            wraplength=480)
        self._cloud_note.pack(anchor="w")

        self._cloud_entry = ctk.CTkEntry(
            frame, width=320, show="\u2022",
            placeholder_text="Paste the key from the provider's site")
        self._cloud_entry.pack(anchor="w", pady=8)

        buttons = ctk.CTkFrame(frame, fg_color="transparent")
        buttons.pack(anchor="w")
        self._cloud_save = ctk.CTkButton(
            buttons, text="Save key", width=110, command=self._save_cloud)
        self._cloud_save.pack(side="left")
        self._cloud_test = ctk.CTkButton(
            buttons, text="Test key", width=110,
            fg_color=theme.CARD_BG, border_width=1,
            border_color=theme.CARD_BORDER,
            command=self._test_cloud_async)
        self._cloud_test.pack(side="left", padx=(8, 0))

        self._cloud_status = ctk.CTkLabel(
            frame, text="", font=theme.font(11), anchor="w",
            justify="left", wraplength=480)
        self._cloud_status.pack(anchor="w", pady=(8, 0))

        ctk.CTkLabel(
            frame,
            text=("Keys live in config.local.json on this machine, never "
                  "in config.json or the repo."),
            font=theme.font(10), text_color=theme.TEXT_MUTED,
            anchor="w", justify="left", wraplength=480,
        ).pack(anchor="w", pady=(6, 0))

        self._cloud_choice_changed()
        return "3. Optional: a free online brain", frame

    def _cloud_provider(self) -> str:
        """The provider picked in the dropdown, or '' for "stay local"."""
        return self._cloud_by_label.get(self._cloud_pick.get(), "")

    def _cloud_choice_changed(self):
        provider = self._cloud_provider()
        if not provider:
            self._cloud_note.configure(text="")
            self._cloud_entry.configure(state="disabled")
            self._cloud_save.configure(state="disabled")
            self._cloud_test.configure(state="disabled")
            return
        row = next(r for r in self._cloud_rows if r["provider"] == provider)
        from assistant.cloud_brain import PRESETS
        key_url = PRESETS[provider].get("key_url", "")
        self._cloud_note.configure(
            text=f"{row['note']}  Get a key: {key_url}".strip())
        self._cloud_entry.configure(state="normal")
        self._cloud_save.configure(state="normal")
        self._cloud_test.configure(state="normal")

    def _save_cloud(self):
        provider = self._cloud_provider()
        ok, message = save_cloud_key(provider, self._cloud_entry.get())
        colour = (theme.SUCCESS if hasattr(theme, "SUCCESS") else "#3fb950") \
            if ok else "#d29922"
        self._cloud_status.configure(text=("\u2714  " if ok else "\u2716  ") +
                                     message, text_color=colour)
        if ok:
            self._cloud_entry.delete(0, "end")

    def _test_cloud_async(self):
        provider = self._cloud_provider()
        if not provider:
            return
        self._cloud_status.configure(
            text="Sending one request to check the key...",
            text_color=theme.TEXT_MUTED)
        self._cloud_test.configure(state="disabled")

        def work():
            # The network call must not run on Tk's thread; only the result
            # is handed back to it.
            ok, message = check_cloud_key(provider)
            ui_queue.post_to(self, lambda: self._show_cloud_test(ok, message))

        threading.Thread(target=work, daemon=True).start()

    def _show_cloud_test(self, ok, message):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self._alive(getattr(self, "_cloud_test", None),
                           getattr(self, "_cloud_status", None)):
            return
        self._cloud_test.configure(state="normal")
        colour = (theme.SUCCESS if hasattr(theme, "SUCCESS") else "#3fb950") \
            if ok else "#d29922"
        self._cloud_status.configure(
            text=("\u2714  " if ok else "\u2716  ") + message,
            text_color=colour)

    def _step_microphone(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        ctk.CTkLabel(
            frame,
            text="The wizard can test the model without a microphone, but "
                 "voice input cannot be faked. Press the button and say "
                 "anything - it is recorded, transcribed with the engine "
                 "you chose, and shown back to you.",
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left", wraplength=480,
        ).pack(anchor="w")
        self._mic_status = ctk.CTkLabel(frame, text="", font=theme.font(12),
                                        anchor="w", justify="left",
                                        wraplength=480)
        self._mic_status.pack(anchor="w", pady=(10, 4))
        ctk.CTkButton(frame, text="Say something", width=140,
                      command=self._check_mic_async).pack(anchor="w")
        return "4. Microphone", frame

    def _check_mic_async(self):
        self._mic_status.configure(text="Listening... say anything.")
        self._advance_running = True
        threading.Thread(target=self._check_mic_sync, daemon=True).start()

    def _check_mic_sync(self):
        result = check_microphone()
        ui_queue.post_to(self, lambda: self._show_mic_result(result))

    def _show_mic_result(self, result):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self._alive(getattr(self, "_mic_status", None)):
            return
        self._advance_running = False
        if result["ok"]:
            self._mic_status.configure(
                text=f"✔  {result['detail']}", text_color="#3fb950")
        else:
            self._mic_status.configure(
                text=f"✖  {result['detail']} You can finish anyway - voice "
                     "input can be checked later in Settings.",
                text_color="#d29922")

    def _step_test(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        ctk.CTkLabel(
            frame,
            text='Send one harmless prompt ("Reply with: ready") straight to '
                 'the model to prove everything is wired up.',
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left", wraplength=480,
        ).pack(anchor="w")
        self._test_status = ctk.CTkLabel(frame, text="", font=theme.font(12),
                                         anchor="w", justify="left",
                                         wraplength=480)
        self._test_status.pack(anchor="w", pady=(10, 4))
        ctk.CTkButton(frame, text='Say this', width=110,
                      command=self._run_test_async).pack(anchor="w")
        return "5. Live test", frame

    def _run_test_async(self):
        self._test_status.configure(text="Asking the model...")
        self._advance_running = True
        threading.Thread(target=self._run_test_sync, daemon=True).start()

    def _run_test_sync(self):
        result = run_live_test("Reply with the single word: ready")
        ui_queue.post_to(self, lambda: self._show_test_result(result))

    def _show_test_result(self, result):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self._alive(getattr(self, "_test_status", None)):
            return
        self._advance_running = False
        if result["ok"]:
            self._test_status.configure(
                text=f"✔  The model replied: {result['detail']}",
                text_color="#3fb950")
        else:
            self._test_status.configure(
                text=f"✖  {result['detail']}  You can finish anyway and fix "
                     "it later with vave doctor.",
                text_color="#d29922")

    # ---- navigation ------------------------------------------------------
    def _advance(self):
        if self._advance_running:
            return
        if self._step < self._LAST_STEP:
            self._step += 1
            self._render()
        else:
            finish_setup()
            self.destroy()

    def _back(self):
        if self._step > 0:
            self._step -= 1
            self._render()

    def _skip(self):
        # Dismissing the wizard counts as done: it must never nag.
        finish_setup()
        self.destroy()
