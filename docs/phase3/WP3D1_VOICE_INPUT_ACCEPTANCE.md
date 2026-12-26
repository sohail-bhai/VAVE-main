# WP-3D.1 — Voice Input, Wake Word, STT & Barge-In Acceptance

- **Base checkpoint (WP-3D.3 pushed & verified):** `origin/feature/alina-conversation-stabilization-wp3d3` (`e8747fbf4d98944ff46e3328fc8219399b2d8e0c`)
- **WP-3D.1 status:** implemented & verified with fake devices / synthetic PCM only; **uncommitted** (not committed or pushed)
- **Hardware rule respected:** zero real microphone/speaker activation, zero personal audio recorded, owner voice settings untouched, no new speech engines installed

---

## 1. Assigned Capability Rows (8/8)

| ID | Capability | Automated Evidence (Fake Devices / Synthetic PCM) | Hardware / Live Evidence Still Needed |
|---|---|---|---|
| `C-04` | Voice loop (default / `--once`) | `test_controller`, `test_wp3d1_voice_input.MicrophoneLifecycleTests` (muted mic skips device, unavailable/permission denied fail cleanly, `pause_threshold` restored, barge-in resumed, device index switch recalibrates, muted mid-capture discards audio) | Live mic smoke on owner hardware (`3H.2`) |
| `C-18` | Emergency keyboard shortcuts | `test_push_to_talk`, `test_wp3d1_voice_input.BargeInAndHotkeysTests` (`INTERRUPT`, `KILL_SWITCH`, `push_to_talk_hotkey` exposed from single source `hotkeys.py`) | Real global hotkey press outside window focus |
| `S-16` | `scripts/wakeword_report.py` | `test_wakeword_measurement`, `test_wp3d1_voice_input` (`summarize()` pairs detections/outcomes and computes false-accept rate) | Owner `wakeword.jsonl` threshold tuning after live use |
| `B-10` | Wakeword worker | `test_wakeword`, `test_wakeword_lazy`, `test_wp3d1_voice_input.WakeWordLifecycleTests` (mute enforced in inner loop & pre-callback, `owwModel.reset()` during `output_pending()`, interruptible `_wakeword_stop.wait(1.0)`, `2.0s` cooldown, PortAudio reset on stream error) | USB mic unplug/replug & acoustic CPU measurement |
| `B-11` | Barge-in listener | `test_barge_in`, `test_wp3d1_voice_input.BargeInAndHotkeysTests` (RMS threshold, noise-floor lift, cooldown, suspend/resume, mid-reply mute immediately stops `_watch()`) | Real speaker-to-mic echo check in owner room |
| `I-07` | faster-whisper STT | `test_speech_lifecycle`, `test_offline_speech`, `test_phase22_followups`, `test_wp3d1_voice_input` (`local_only` uses Whisper when installed, CUDA→CPU fallback) | Real voice-pack Whisper latency/accuracy on owner hardware |
| `I-08` | SpeechRecognition (Google web STT) | `test_phase22_followups`, `test_wp3d1_voice_input` (`WaitTimeoutError`/`UnknownValueError`/`RequestError` return `""` honestly; **`cloud_routing_mode="local_only"` now blocks Google Web STT**) | Owner decision on `online_speech_allowed` covering Google STT (see §3) |
| `I-09` | openWakeWord (ONNX) | `test_wakeword`, `test_wakeword_lazy` (bundled `hey_jarvis` loads; missing bundled name falls back; custom `.onnx` path fails closed) | Acoustic false-accept/miss rate with real room noise (custom `"Hey Alina"` ONNX model not yet trained) |

---

## 2. Confirmed Defects Fixed in WP-3D.1

1. **`assistant/wakeword.py`:**
   - Inner capture loop now checks `microphone_muted` every chunk and again immediately before calling `_wakeword_callback()`.
   - Calls `owwModel.reset()` (when present) while `output_pending()` is true so stale pre-playback audio features cannot cause immediate self-wake after TTS ends.
   - Added `_WAKEWORD_COOLDOWN_SECONDS = 2.0` monotonic cooldown against duplicate back-to-back triggers.
   - Replaced blocking `time.sleep(1)` after callback with interruptible `_wakeword_stop.wait(1.0)`.
   - Terminates and resets `audio = None` on stream error so PortAudio refreshes device enumeration on reconnect/default-device change.
2. **`assistant/barge_in.py`:**
   - Inner `_watch()` loop now checks `_enabled()` so muting the microphone mid-reply stops PCM reads immediately.
3. **`assistant/speech.py`:**
   - Tracks `_CALIBRATED_INDEX` alongside `MIC_CALIBRATED` so changing `microphone_index` triggers recalibration for the new device.
   - `active_engine()` now checks `cloud_routing_mode == "local_only"` so explicit local-only routing never sends microphone audio to Google Web STT (`"whisper"` if installed, else `"unavailable"`).

---

## 3. Speech Privacy Permission Matrix (`online_stt_allowed` vs `online_speech_allowed` vs `local_only`)

| Setting | Default | Scope | Independent? | Enforced In |
|---|---|---|---|---|
| `online_stt_allowed` | `False` | Google Web STT (mic audio leaving machine) | Yes — never inferred from `online_speech_allowed` | `config_defaults.py`, `guard.py` (hard-denied via tool), `settings_transfer.py` (non-transferable), `speech.py` (`_online_stt_allowed`, `active_engine`, `listen`), `doctor_system.py` |
| `online_speech_allowed` | `False` | Edge TTS (online synthesis) | Yes — never authorizes STT | `config_defaults.py`, `guard.py`, `settings_transfer.py`, `speech.py` |
| `cloud_routing_mode` | `"auto"` | `"local_only"` overrides **both** cloud LLMs and online STT | Stricter override | `cloud_brain.py`, `speech.py::_online_stt_allowed()` |

- Transcript wake-word note: `identity.voice_request()` accepts `Alina`, `Hey Alina`, `Hey, Elena`, `Hey Vave`, and `Jarvis`; `Okay Alina` is not yet an explicit prefix, and acoustic openWakeWord still ships `hey_jarvis` as the bundled fallback (transcript matching ≠ acoustic wake-word accuracy).

---

## 4. Verification Status

- Focused WP-3D.1 suites (`test_wp3d1_voice_input`, `test_wakeword`, `test_wakeword_lazy`, `test_wakeword_measurement`, `test_barge_in`, `test_push_to_talk`, `test_speech_lifecycle`, `test_offline_speech`, `test_phase22_followups`, `test_no_new_silent_handlers`, `test_no_silent_errors`): **`117/117 OK`** (`test_wp3d1_voice_input` `12/12 OK` in `0.315s`).
- `compileall`, `phase3_audit.py --check` (`rows=467`, `CHECK OK`), `git diff --check -- ':!config.json'`: **`c1=0 c2=0 c3=0`**.
- Full isolated non-input desktop `--strict-warnings` gate (`E:\tmp\alina-wp3d1-verify-logs\verified.log`): **`Ran 3576 tests in 1142.873s`, `OK (skipped=3)`, `GATE_EXIT=0`, `real config unchanged: True`** (3 expected skips: 1 live Netflix model test + 2 interactive Notepad tests).

---

## 5. Proposed WP-3D.1 Commit Groups (NOT YET COMMITTED)

1. **`fix(voice): harden wakeword mute/reset/cooldown, barge-in mute, mic recalibration, and local_only STT`**
   - `assistant/wakeword.py`
   - `assistant/barge_in.py`
   - `assistant/speech.py`
2. **`test(voice): add WP-3D.1 synthetic offline audio/wake/STT suite and acceptance doc`**
   - `tests/test_wp3d1_voice_input.py`
   - `docs/phase3/WP3D1_VOICE_INPUT_ACCEPTANCE.md`

---

## 6. Recommended Next Step — `WP-3D.2` Plan

After owner reviews WP-3D.1 (and optionally verifies live mic/hotkey/echo on hardware):
1. Audit `WP-3D.2` TTS/output & voice-pack manifest rows (`S-09`, `M-06`, etc.) without changing the owner's configured voice or restarting voice-quality experiments.
2. Test Kokoro/Piper/pyttsx3 fallback order, cancellation mid-synthesis, temp WAV cleanup, `online_speech_allowed=False` blocking Edge TTS, and voice-pack manifest integrity with synthetic outputs only.
3. Run the isolated `--strict-warnings` gate before any commit.
