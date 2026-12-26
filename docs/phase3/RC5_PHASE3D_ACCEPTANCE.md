# RC5 — Phase 3D Final Acceptance Report (Voice, Text & Conversation)

- **Branch:** `feature/alina-conversation-voice-rc5` (ancestry from `a619a0e0762c4ee799c2804f106f15106d0a26a7`, `e8747fb`, `RC4` @ `3e96938`)
- **Scope:** Closes Phase 3D (`WP-3D.3` Conversation Core, `WP-3D.1` Voice Input & Wake Word, `WP-3D.2` Speech Output & Voice Pack) plus independent-review hardening. **Does not merge into `main`. Does not begin Phase 3E.**
- **Preserved open items:** `F-07` open; `DEF-26..28` assigned to `WP-3E.1`; `T-086` assigned to `WP-3E.3`; cloud routing disabled by default; owner `config.json` untouched (`SHA-256: B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942`).

---

## 1. Independent-Review Hardening Resolutions

1. **Part 1 — Deterministic correction execution safety (`assistant/command_chain.py`, `assistant/agent_tools.py`, `assistant/agent_loop.py`):**
   - Added `resolve_correction(text)` in `command_chain.py`, returning `(active_text, discarded_clauses)` for chain delimiters, inline correction commas (`"Search for cats, no, search for dogs."`), `"actually use ... instead"`, and pure cancellations (`"Open Chrome then never mind"` → `""`, `tools=False`).
   - Added `discarded_targets_for()` and `contradicts_discarded()` in `agent_tools.py`, and enforced pre-dispatch veto inside `agent_loop.py` across target-bearing args (`app_name`, `name`, `title`, `window_title`, `query`, `url`, `to`, `recipient`, `path`, `file_path`, `dst`, `new_name`, `workspace`). Shared targets preserved (e.g., `rename report.pdf to old.pdf, actually rename report.pdf to final.pdf` blocks `old.pdf`, allows `report.pdf` and `final.pdf`).
   - Updated `test_adversarial_model_calling_discarded_clause_is_deterministically_blocked` (retaining historical reproduction comment) to assert `launched == []` even when a misbehaving model proposes discarded `"chrome"`.
2. **Part 2 — Unified quote-aware segmentation (`assistant/command_chain.py` + `assistant/agent_tools.py`):**
   - `split_steps()` now reuses `command_chain.split_unquoted_clauses()` and `command_chain.resolve_correction()`. Supports ASCII/Unicode quotes (`“…”`, `‘…’`), escapes, multiline code, tabs/indentation, Windows paths, and literal semicolons/keywords.
   - `Type "first then open Chrome" then save` now returns `['Type "first then open Chrome"', 'save']` in **both** `split_chain()` and `split_steps()`.
3. **Part 3 — Real WAV integrity & manifest status (`assistant/speech.py`, `assistant/local_voice.py`, `assistant/voice_pack.py`, `scripts/build_voice_pack.py`):**
   - `_validate_wav_file()` validates RIFF/WAV header, uncompressed PCM (`NONE`), channels (`1`/`2`), sample width (`1..4`), sample rate (`8000..96000`), `nframes > 0`, and exact readable frame bytes without rejecting short quiet pauses.
   - `obsolete()` in `_audio_worker` now also checks `not _speech_enabled` and `get_setting("speech_enabled", True) is False` so muting speech mid-queue prevents playback.
   - `voice_pack.manifest_status()` classifies packs cleanly as `"verified"`, `"legacy_unverified"`, or `"invalid"`.
4. **Part 4 — Actual offline synthesis benchmarks (file-only sinks, zero speaker playback):**
   - **`pyttsx3` (Windows SAPI, 3 runs):** `cold_init_ms = 299.9 ms`, `median_ms = 60.2 ms`, `max_ms = 118.8 ms`, `median_rtf = 0.013`.
   - **`piper` (`en_US-ryan-medium.onnx`, 3 runs):** `cold_init_ms = 1,793.1 ms`, `median_ms = 104.2 ms`, `max_ms = 3,996.6 ms` (first JIT run), `median_rtf = 0.036`.
   - **`kokoro_onnx`:** unavailable (not installed in base venv).
   - **`pocket_tts`:** unavailable (not installed in base venv).
   - **Text prep & interrupt (fake sink):** `spoken_avg_ms = 0.055 ms`, `chunks_avg_ms = 0.183 ms`, `interrupt_ms = 0.561 ms` (`<200 ms` target). *Not claimed as physical speaker latency.*
5. **Part 5 — Streaming & natural delivery status:**
   - **Implemented:** phrase-level chunked enqueueing inside `speech.speak()` via `speech_text.chunks()` (`<=220`-char sentence boundaries; code/URLs summarized for audio while GUI retains full text; serious/numeric long replies direct user to full screen).
   - **Not implemented (deferred):** token-level live model-to-TTS streaming (avoids speaking speculative action success or sensitive content before policy checks).
6. **Part 7 — Speech privacy permission matrix (strictly independent):**
   - `online_stt_allowed`: default `False` (Google Web STT; never inferred from `online_speech_allowed`).
   - `online_speech_allowed`: default `False` (Edge TTS; never authorizes STT).
   - `cloud_routing_mode="local_only"`: overrides both cloud LLMs and online STT.
   - `microphone_muted` and `speech_enabled` remain independent (all 4 combinations verified).
   - All 11 combinations in `test_full_stt_permission_matrix` passed with zero outbound calls.
7. **Part 8 — Personality & `qwen2.5:3b` limitations (retained baseline in `WP3D3_PERSONALITY_REVIEW.md`):**
   - 22 verbatim offline `qwen2.5:3b` responses recorded separately from deterministic replies. Known 3B limits: occasional corporate `"How can I assist you today?"`, repeated `"Sure"` openers, minor factual slip (`14_negation`), and weak Romanized Hinglish (`"Nahi rehne do."` mistranslated to Devanagari).

---

## 2. All 19 Phase 3D Capability Rows (Honest Evidence Reconciliation)

No simulated wake-word or null-sink playback test was promoted to live hardware verification.

- **WP-3D.3 (5 rows):** `V-01` (mocked fallback/cancel/context-fail covered; live Ollama remains `3H.2/3H.3`), `V-07`, `V-34`, `C-05`, `B-09`.
- **WP-3D.1 (8 rows):** `C-04`, `C-18`, `S-16`, `B-10`, `B-11`, `I-07`, `I-08`, `I-09` (fake devices/synthetic PCM verified; live mic/acoustic wake-word/echo remain `BLOCKED BY ENVIRONMENT` / `3H.3`).
- **WP-3D.2 (6 rows):** `S-09`, `B-08`, `I-04`, `I-05`, `I-06`, `M-06` (real offline `pyttsx3` + `piper` file synthesis measured; audible playback/device loss/Kokoro remain `3H.3`).

Project-wide audit totals unchanged in `FEATURE_HEALTH_MATRIX.md`: `rows=467`, `E0=14, E1=126, E2=264, E3=63`, `VERIFIED WORKING=256`, `UNVERIFIED=89`, `BLOCKED BY OWNER ACTION=49`, `BLOCKED BY ENVIRONMENT=39`, `PARTIALLY WORKING=28`, `DECOMMISSIONED=5`, `BROKEN=1` (`T-086`).

---

## 3. Recommended `WP-3E.1` Starting Point

Begin **`WP-3E.1 — AI Model Providers, Routing, Cloud & Evaluation`**:
- Resolve `DEF-26`, `DEF-27`, `DEF-28` and `DEF-18` (P-17 doc count drift).
- Provider tier routing matrix tests (`P-22`, `V-08`), circuit breaker state tests (`B-06`), Cloud Brain key masking/redirect checks (`C-16`, `I-03`), idle model unload (`B-27`), and Ollama directory mgmt (`I-31`).
- Keep `F-07` open, `T-086` assigned to `WP-3E.3`, and cloud routing disabled by default.
