# WP-3D.2 — Speech Output, Voice Pack & RC5 Readiness Review

- **Base checkpoint (WP-3D.1 pushed & verified):** `origin/feature/alina-voice-input-stabilization-wp3d1` (`a619a0e0762c4ee799c2804f106f15106d0a26a7`)
- **WP-3D.2 status:** implemented & verified offline with fake synthesis/playback sinks; **uncommitted** (no RC5 created, Phase 3E not started)
- **Voice preference respected:** owner's configured voice untouched; zero large auditions generated; no new speech engines installed; zero real speaker/mic activation

---

## 1. Assigned Capability Rows (6/6)

| ID | Capability | Automated Offline Evidence | Hardware / External Evidence Still Needed |
|---|---|---|---|
| `S-09` | `scripts/build_voice_pack.py` | Deterministic `write_manifest()` (sorted keys + SHA-256 checksums + `schema_version: 1`) tested in `test_wp3d2_speech_output.VoicePackManifestTests` | Full pack build on machine with `faster-whisper` + `piper-tts` installed |
| `B-08` | Speech audio worker + cadence | `test_speech_lifecycle`, `test_wp3d2_speech_output` (muted skips enqueue/synthesis, `<200 ms` interrupt drains queue, `obsolete()` checked across `pygame` loop and pre-`start_cb`, zero overlapping workers, late worker isolation) | Live speaker callback timing & device-loss check |
| `I-04` | Edge TTS (cloud neural) | Verified `online_speech_allowed=False` blocks Edge TTS even when `online_stt_allowed=True`; circuit breaker skips `CircuitOpen` failures; `obsolete()` exits playback loop cleanly | Live Edge TTS proof (only if owner enables `online_speech_allowed`) |
| `I-05` | Piper TTS (offline) | Empty/corrupt WAV (`<= 44` bytes) and `fps <= 0` rejected cleanly so fallback reaches `pyttsx3`; temp files cleaned in `finally` | Owner audible Piper playback with real `en_US-ryan-medium.onnx` |
| `I-06` | `pyttsx3` / Windows system voice | Active engine stop on interrupt, `obsolete()` check right before `start_cb(text)` so cancelled lines never announce playback | Real Zira/system callback timing & audio-device unplug |
| `M-06` | Packaged voice pack (`assistant/voice_pack.py`) | `verify_manifest()` passes valid & legacy packs, fails closed on corrupt JSON, unsupported schema, missing file, checksum mismatch, and `../` path traversal; `local_voice` raises clear `FileNotFoundError` when `ALINA_VOICE_PACK` unset or incomplete | End-to-end installer extraction & real Kokoro/Whisper load |

---

## 2. Confirmed Defects Fixed in WP-3D.2

1. **`assistant/speech.py`:**
   - `_offline_wav()` now validates output WAV exists and exceeds the 44-byte WAV header for both **Kokoro** and **Piper**; empty/truncated output falls through cleanly to `pyttsx3` instead of failing later in `wave.open`.
   - Edge TTS `pygame.mixer.music.get_busy()` loop now checks `not obsolete()` for immediate exit on cancel/stop even if a mixer reports busy.
   - Guarded `wave.getframerate() <= 0` before division (prevents `ZeroDivisionError` on corrupt WAV).
   - Added pre-`start_cb(text)` `obsolete()` check in `pyttsx3` branch so cancelled utterances never emit `speech_started`.
2. **`assistant/local_voice.py`:**
   - Validates `ALINA_VOICE_PACK` before importing optional `soundfile` (clean `FileNotFoundError` instead of bare `KeyError`).
   - Validates `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` exist inside `load(pack)` (preserving mock compatibility in `test_conversational_speech`).
3. **`scripts/build_voice_pack.py` & `assistant/voice_pack.py`:**
   - Added deterministic sorted `manifest.json` (`schema_version: 1`, `packages`, `files` SHA-256 map) and deterministic zip entry ordering in `build_voice_pack.py`.
   - Added `verify_manifest(directory)` in `voice_pack.py` (accepts legacy packs without manifest with explicit note; rejects corrupt JSON, wrong schema, missing assets, checksum mismatches, and path traversal).

---

## 3. Offline Performance & Resource Measurements (Fake Sinks — No Physical Speaker Claim)

| Metric | Measured Value | Target | Notes |
|---|---|---|---|
| `speech_text.spoken()` avg | `0.055 ms` | — | 100 iterations, code/URL/markdown/date/unit formatting |
| `speech_text.chunks()` avg | `0.183 ms` | — | Splits `>220`-char turns on sentence boundaries without breaking decimals/titles |
| `interrupt_speech()` stop latency | **`0.561 ms`** | `<200 ms` | Drained 10 queued items, `0` stale items, `0` cancelled `start_cb` calls |
| Memory growth (200× `chunks()`) | `<2 MB` (asserted) | Bounded | `tracemalloc` verified inside `test_wp3d2_speech_output` |
| Cold/warm Kokoro & speaker latency | *Not measured here* | `<500 ms` warm first buffer | Optional `soundfile`/`kokoro_onnx` and hardware speaker excluded in offline env |

*Note on streaming:* `speech_text.chunks()` splits completed responses into bounded `<=220`-char sentence phrases; token-level streaming TTS from a live model is not implemented yet (honestly deferred — prevents speaking speculative action success or sensitive content before policy checks).

---

## 4. Verification Status

- Focused WP-3D.2 suites (`test_wp3d2_speech_output`, `test_voice_pack`, `test_speech_lifecycle`, `test_conversational_speech`, `test_offline_speech`, `test_no_new_silent_handlers`, `test_no_silent_errors`): **`45/45 OK` (`8.166s`)**.
- `compileall`, `phase3_audit.py --check` (`rows=467`, `CHECK OK`), `git diff --check -- ':!config.json'`: **`c1=0 c2=0 c3=0`**.
- Full isolated non-input desktop `--strict-warnings` gate (`E:\tmp\alina-wp3d2-verify-logs\verified.log`): **`Ran 3604 tests in 1154.345s`, `OK (skipped=3)`, `GATE_EXIT=0`, `real config unchanged: True`** (3 expected skips: 1 live Netflix model test + 2 interactive Notepad tests).

---

## 5. Proposed WP-3D.2 Commit Groups (NOT YET COMMITTED)

1. **`fix(speech): validate offline WAVs, guard cancel loops, and add deterministic voice-pack manifests`**
   - `assistant/speech.py`
   - `assistant/local_voice.py`
   - `assistant/voice_pack.py`
   - `scripts/build_voice_pack.py`
2. **`test(speech): add WP-3D.2 offline speech-output, manifest, and integrated flow suite`**
   - `tests/test_wp3d2_speech_output.py`
   - `docs/phase3/WP3D2_SPEECH_OUTPUT_ACCEPTANCE.md`
   - `docs/phase3/PHASE_3_TODO.md`

---

## 6. RC5 Readiness Review (Not Created Yet)

- **Ready for owner RC5 authorization:** all three Phase 3D work packages (`WP-3D.3` pushed @ `e8747fb`, `WP-3D.1` pushed @ `a619a0e`, `WP-3D.2` gate-verified uncommitted @ `3,604/3,604`) cover software reliability, strict independent privacy consent (`online_stt_allowed` vs `online_speech_allowed` vs `local_only`), literal preservation, `split_steps` correction handling, cold-start routing latency (`2,707 ms → 2.16 ms`), CLI one-shot DB cleanup, and deterministic voice-pack manifests.
- **Still open / honestly bounded (do NOT block Phase 3E, DO block production voice claim):**
  - Live hardware verification (`3H.2`/`3H.3`): real mic/wake acoustic accuracy, custom `"Hey Alina"` ONNX model, real speaker echo/barge-in, Kokoro/Piper audible output, live Ollama fallback evidence (`3D.3-04`).
  - `qwen2.5:3b` quality notes: weak Romanized Hinglish generation & occasional `"How can I assist you today?"` opener (recorded honestly in `WP3D3_PERSONALITY_REVIEW.md`).
  - Preserved items: `F-07` open, `DEF-26..28` assigned to `WP-3E.1`, `T-086` assigned to `WP-3E.3`, cloud routing disabled.
