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

import json
import threading
import urllib.request

import customtkinter as ctk

from assistant.config import get_setting, update_setting
from gui import theme, ui_queue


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
                "model": model}
    names = [m.get("name", "") for m in payload.get("models", [])]
    if model in names or any(n.startswith(model + ":") for n in names):
        return {"ok": True, "detail": f"{model} is ready", "model": model}
    return {"ok": False, "detail": f"{model} is not pulled yet", "model": model}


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
        for line in process.stdout or []:
            line = line.strip()
            if line and progress:
                progress(line[:120])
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
            [{"role": "user", "content": text}], model=model)
        reply = (reply or "").strip()
        if reply:
            return {"ok": True, "detail": reply[:200]}
        return {"ok": False, "detail": "The model returned nothing."}
    except Exception as error:
        return {"ok": False, "detail": f"Model call failed: {error}"}


def finish_setup() -> None:
    """Mark setup done so the wizard never shows again."""
    update_setting("setup_complete", True)


class SetupWizard(ctk.CTkToplevel):
    """Modal, four-step setup. Steps may be skipped; nothing blocks."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Welcome to VAVE")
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

    # ---- step rendering -------------------------------------------------
    def _render(self):
        for child in self._body.winfo_children():
            child.destroy()
        title, body = [
            self._step_welcome,
            self._step_brain,
            self._step_speech,
            self._step_test,
        ][self._step]()
        ctk.CTkLabel(self._body, text=title,
                     font=theme.font(17, "bold")).pack(anchor="w", pady=(0, 10))
        body.pack(fill="both", expand=True)
        self._back.configure(state="normal" if self._step else "disabled")
        self._next.configure(text="Finish" if self._step == 3 else "Next")
        self._advance_running = False

    def _step_welcome(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        ctk.CTkLabel(
            frame,
            text=("VAVE is your local-first AI assistant. Three things make it\n"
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
        return "Welcome to VAVE", frame

    def _step_brain(self):
        frame = ctk.CTkFrame(self._body, fg_color="transparent")
        self._brain_status = ctk.CTkLabel(frame, text="Checking...",
                                          font=theme.font(12), anchor="w",
                                          justify="left", wraplength=480)
        self._brain_status.pack(anchor="w")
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
        if result["ok"]:
            self._brain_status.configure(
                text=f"✔  {result['detail']}",
                text_color=theme.SUCCESS if hasattr(theme, "SUCCESS")
                else "#3fb950")
        else:
            self._brain_status.configure(
                text=("✖  " + result["detail"] +
                      "\nStart Ollama, then press Try again. You can also "
                      "skip and configure later."),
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
            pass

    def _speech_installed(self, ok):
        try:
            if not self.winfo_exists():
                return
        except Exception:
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
                    text="Installed, but not detected yet - restart VAVE to "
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
        return "3. Live test", frame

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
        if self._step < 3:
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
