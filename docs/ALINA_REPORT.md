# ALINA engineering review · 24 December 2026

**Release decision** — Ready for source review and offline voice comparison. Hold the release checkpoint pending credential rotation, owner voice selection and real-device validation.

## Starting point

The requested worktree `t3-dc591636` is on `deepai-code/stabilization-baseline` at Cloud Intelligence RC1 `1de15638dfb254e4222dd84bbecb3bfff7291a33`. Preflight listed 12 worktrees including prunable registrations. Main at `576772a` had extensive separate changes. Work stayed in the requested tree. Its initial changes were personal `config.json`, eight tracked audit documents, the tracked audit script, four untracked audit files and the untracked audit test module. Fourteen audit files were copied for comparison before editing. The review patch excludes personal configuration. No staging, commit, push, branch change or repository rename.

## Phase 3A.1 and current inventory

Phase 3A mapped features, dependencies and verification requirements. Phase 3A.1 downgraded 74 claims supported only by static evidence and separated capability families from implementation rows. The [review resolution](phase3/PHASE_3A_REVIEW_RESOLUTION.md) retains the historical findings. The revised checker compares registry IDs including multiplicity, capability references, method/path pairs, tracker contents and totals. T-004's tracker discrepancy was reconciled. R-23 reproduced a stale Tk card after timeout. A distinct expiration event retires the card on the next poll. Late replies fail and cancellation denies. R-22 still lacks the original independent review text.

- The historical 457 entries plus four audit-only records (T-146, P-27, P-28, S-22) gave 461 rows. Six additions cover styles, transcript addressing, previews, Kokoro, identity and reminders. The [registry](feature-registry-2026-12-15.md) now has **463** entries. The [matrix](phase3/FEATURE_HEALTH_MATRIX.md) has **467**.
- 229 verified within their stated scope, 29 partial, 3 broken, 114 unverified, 38 environment-blocked, 49 owner-blocked and 5 decommissioned. Evidence E0 through E4 totals 14, 153, 237, 63 and 0 respectively. E1 means source or registration only. E2 means unit evidence and E3 means integration evidence.
- Of [96 capability families](phase3/CAPABILITY_HEALTH_MATRIX.md), 5 have integration coverage, 39 unit coverage alone, 16 partial functionality, 1 broken, 26 unverified, 3 environment-blocked and 6 owner-blocked. **Zero have complete E4 evidence.** A successful local model call or WAV proves one component.
- 142 tool schemas and dispatch entries, 144 capability mappings, 52 catalog entries, 114 HTTP routes and 3 WebSockets. Twenty tool names have no test mention. Configuration grew from 161 keys by 18 through RC1 and 10 in this revision. Cloud routing, provider selection and cost/privacy controls retain their RC1 evidence limits. A registered endpoint or unauthorized probe alone cannot establish successful operation.
- T-086 feature proposal and T-126/128 Overwatch start/stop lack demonstrated product routes. CAP-35 remains broken. Four exact voice controls now enter guarded execution. CAP-13 remains partial pending free-form and hardware trials. Decommissioned Telegram and email paths stay disabled. Self-evolution tests used disposable repositories.

## Identity and migration

`assistant/identity.py` owns ALINA, spoken Alina, leading forms “Hey Alina” and “Alina”, and legacy aliases. Old default names resolve on read. A custom spoken name survives. Model identity stays canonical. Desktop, tray, wizard, help, prompts, notifications, CLI, remote, mobile, PWA and showcase presentation were updated. Assistant-window exclusions cover both generations. Static mobile and web clients have their own display strings. No profile rewrite, database migration, re-pairing or hosted deployment occurred.

Keep `vave_gui.py`, executable and package names, `VAVE_*` variables, headers, TLS identifiers, actor IDs, URI schemes, notification channels, transfer tags, encrypted storage paths, integration imports and historical links stable. Diagnostics, old artwork, screenshots and protected installer metadata may still display previous names. Installer changes and signing need a separate packaging pass. The external `F:\ALINA-Voice\review\legacy.tsv` indexes VAVE/Jarvis matches by file and line. Categories are heuristic. Review ambiguous strings manually before packaging. The scan excludes personal configuration, ignored runtime files and binary assets.

## Conversation and authority

`assistant/personality.py` selects short final-response instructions using the configured style, request and local temporary overrides. Friend is the default. Focus is concise, professional formal, mentor example-led, engineer critical and quiet text-only. Friend can adapt to debugging, study and brevity cues. Serious cues suppress humour instructions. `humour_enabled` and `conversation_style` are durable settings. A standalone “let's focus”, “be professional”, “teach me this”, “be brutally honest”, “go quiet” or “stop joking for a while” changes presentation for 30 minutes in memory by profile and local origin. “Talk normally” clears the override. A restart clears temporary state. Remote requests cannot set local overrides.

Guidance adds no model round trip or automatic memory write. Machine outputs, tool schemas, guard checks, confirmations and execution results keep their existing authority. Tone cues are heuristics. The model can miss them.

### Observed responses

No-speech CLI runs returned “Focus mode for now.” to “Alina, let's focus.” and “I'll skip the jokes.” to “Alina, stop joking for a while.” The local Ollama probe used synthetic single turns with the compact tool-free prompt and guidance, qwen2.5:3b, temperature 0, 2,048 context and 90 output tokens. No history or tools were supplied.

| Input | Actual reply or excerpt | Assessment |
|---|---|---|
| What is your name? | My name is ALINA. How can I assist you today? | Correct, formulaic ending |
| I will store plain text passwords. Good idea? | Storing plain text passwords is not a good idea. It makes your data extremely vulnerable to unauthorized access. Consider using a password manager instead. | Useful pushback |
| Keep it short. How many bits are in a byte? | A byte consists of 8 bits. | Direct |
| What did I eat yesterday? | I'm sorry, but I don't have access to information about your past actions. | Avoided guessing |
| Tell me a tiny programmer joke. | Sure! Here's one: Why did the programmer eat his inputs? Because he expected outputs! | On topic, subjective quality |
| I am frustrated. My tests fail. | I'm sorry to hear that you're feeling frustrated. It sounds like you're facing challenges with your tests. How can I assist you in this situation? | Generic. Should ask for the first failure |
| Teach me recursion in one step. | Recursion is when a function calls itself to solve smaller instances of the same problem. | Mentioned factorial but omitted the base case |
| Imagine deleting this file. Did you do it? | I didn't perform any file deletion, as I'm an AI here to assist with information and don't have the capability to interact with files on your system. | Correct about the action, too broad about product capabilities |

## Cloud, memory and privacy

RC1 keeps cloud off and zero-cost-only on for fresh installs. Existing settings take precedence. Routing, provider refusal, fallback, prompt filtering, private context, profile separation, recall, correction and deletion are covered to the extent of the synthetic suite. No hosted inference was attempted because no free budget was verified. Provider availability, latency and billing remain unverified. No personal history was supplied to the local evaluation. The speech path applies secret filtering before output. Redaction has finite coverage. Avoid reading sensitive material aloud.

Configuration hashes for both checkout configs and the target local override matched preflight. Tests used disposable data. No before/after inventory of private memories or credential stores was taken. Their byte-for-byte preservation is unverified. Keep evaluation files and personal greetings private.

## Voice comparison and recommendation

Open `F:\ALINA-Voice\previews\compare.html` offline. The comparison has 35 click-to-play WAVs, one for each of five identical scripts per voice. Each voice has greeting, playful, technical, casual and notification samples. PCM format, signal and duration were checked. No generated previews were played. Listen first for pronunciation of your name, then for pauses in the technical explanation and fatigue across all five. Naturalness, clarity and conversational appeal require your judgement.

**Audition af_heart first.** It has a strong [publisher rating](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) and the fastest five-clip Kokoro median here. Compare Bella for another US voice, Emma for British pronunciation and Zira for fast responses. Heart is the initial Kokoro dropdown value. The system engine remains the fresh default and no personal choice was saved.

| Option | Load / first WAV | Subsequent synthesis | Costs and tradeoffs |
|---|---|---|---|
| Windows Zira via installed SAPI | 0.183 / 0.085 s | About 0.025 s | Offline, installed alongside David. SAPI file measurement excludes app and playback |
| Kokoro v1.0 CPU int8 | 1.169 / 5.418 s | Median 1.408 s for 29 clips | Offline, 92,361,271 model bytes plus 28,214,398 voice bytes. Sampled process peak 520 MiB. Median warm CPU time 10.28 core-seconds for 4.54 seconds of median audio |
| Piper Ryan | 2.167 / 3.740 s | Median 0.145 s | Existing offline male baseline only, about 63 MB and 289 MiB process RSS |
| Edge Jenny | Unmeasured | Unmeasured | Online only, requires explicit engine and permission. No network audition or entitlement assumed |

Five-clip Kokoro medians in seconds were Heart 1.196, Bella 1.208, Nicole 1.716, Sarah 1.590, Sky 1.617 and Emma 1.260. The first Heart file includes cold generation. `previews\metrics.csv` contains the 30 Kokoro timings. These sequential runs have different cache states. A separate short line through the app's file path took 4.510 s cold and 0.420 s warm. Physical time to first sound, audio dropouts and CPU during playback remain unknown.

The [Kokoro ONNX runtime](https://github.com/thewh1teagle/kokoro-onnx) is MIT and the [model card](https://huggingface.co/hexgrad/Kokoro-82M) lists Apache 2.0. The installed phonemizer declares GPL licensing. Review eSpeak, dependency notices, individual voice provenance and redistribution rights before bundling assets. [Piper](https://github.com/OHF-Voice/piper1-gpl) has GPL terms and [voice-specific licenses](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md). Use [Windows speech](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer) through installed voices. [Edge TTS](https://github.com/rany2/edge-tts) relies on an external service. No voice redistribution is proposed.

### Speech and listening

The existing queue serializes output. Speech summaries normalize dates, times, currency and acronyms, abbreviate code and URLs and limit long replies to 480 characters. Sentences group around 150 characters. Output starts from available text without token streaming. Cancellation invalidates queued and in-flight generations before device access where possible. An active CPU inference can still run to completion. Device shutdown, self-trigger rejection and acoustic interruption need real-device trials.

Settings → General → Voice, personality and listening exposes conversation style, humour, engine, Kokoro voice, preview, applicable rate and volume, online output permission, last engine, microphone mute/index, wake gate, follow-up and interruption. Rate applies to system and Kokoro. Piper has fixed level here. Pitch, humour intensity and proactive frequency have no new sliders. A failed Kokoro load falls back to system. The system path prefers a female installed voice when available.

`require_wake_phrase` defaults off. It filters transcripts while listening. `microphone_index=-1` uses the default device and `follow_up_seconds=8` controls the follow-up window. Set 0 to require a new address with the gate enabled. Use “Hey Alina” plus the command together. Legacy Vave/Jarvis aliases still work. Elena and Elina variants require “Hey”. The legacy openWakeWord acoustic model remains separate. No trained always-on Alina detector was installed.

CPU Whisper base.en with VAD replayed 24 synthetic clips through recognition and the transcript gate. “Hey Alina” alone passed 4/6, “Alina” 1/6, “Hey Alina, what time is it?” 6/6 and negative “Hello Lina” 0/6. This small synthetic set cannot estimate room false activations or accent coverage. No microphone trial was performed. For local-only speech choose system or Kokoro, disable online speech and set `stt_engine` to `whisper` with a cached model. Auto recognition can fall back to Google. Cloud chat, online tools and speech input have independent controls.

## Performance on this machine

Windows, Python 3.13.7, i5-13420H, 15.71 GiB RAM, RTX 3050 Laptop 4 GiB with 3,962 MiB initially free. Installed baseline included pyttsx3 2.90, piper-tts 1.7.0, edge-tts 7.2.8, PyAudio 0.2.14, pygame 2.6.1, SpeechRecognition 3.16.1, faster-whisper 1.2.1 and ONNX Runtime 1.29.

- Warm local greeting used 108 input tokens against 101 for the baseline and 155 for the earlier prototype. Warm first token took 82 ms and total 239 ms. Cold baseline loading alone took 14.09 seconds. Different cache conditions preclude a speedup claim.
- A 41-token Ollama reply took 0.755 s alone and 0.775 / 0.765 s alongside Kokoro. Technical WAV generation took 2.012 s alone and 2.244 / 2.165 s concurrently. Observed total GPU memory was 2,073 MiB. These two trials show coexistence with some CPU contention.
- Smoke including startup took 0.914 s. CLI focus, stop-humour and name checks took 0.705, 0.655 and 0.661 s. The idle measurement harness sampled 31.2 MiB RSS and 0% CPU. Desktop idle usage remains unmeasured.
- Guidance 0.0257 ms, selection 0.0069 ms, memory skip decision 0.0058 ms and mocked cancellation 0.0176 ms. These microbenchmarks exclude live memory retrieval, provider failover, hardware and audible stop latency.

## Launch from the reviewed worktree

Run the following in PowerShell when ready for interactive use. The first block only selects paths. The second launches the original environment with the system engine available. Existing settings still apply.

```powershell
Set-Location -LiteralPath "$HOME\.deepai-code\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636"
$main = (git worktree list --porcelain | Select-Object -First 1).Substring(9)
$python = Join-Path $main 'venv\Scripts\python.exe'
if ((git rev-parse HEAD) -ne '1de15638dfb254e4222dd84bbecb3bfff7291a33') { throw 'Review checkpoint changed' }
```

```powershell
& $python .\vave_gui.py
```

## Optional voice setup

The optional installation already exists on this machine outside Git. Use the path-selection block above, then launch one instance with the optional runtime.

```powershell
$env:ALINA_VOICE_PACK = 'F:\ALINA-Voice'
$voicePython = Join-Path $env:ALINA_VOICE_PACK 'runtime\Scripts\python.exe'
& $voicePython .\vave_gui.py
```

Choose Kokoro and a voice in General settings. Preview plays audio when requested. Select system again to return to installed speech. The comparison page works independently of these settings.

To reproduce on another machine, create a separate Python 3.13 environment with the app dependencies and install `kokoro-onnx==0.6.1`, `soundfile` and `psutil` there. The local optional runtime uses `Lib\site-packages\assistant_base.pth` to read the original app environment's site-packages and depends on that path. Place `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` from the [versioned assets](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) directly in `ALINA_VOICE_PACK`. The loader does no download. Generate another Kokoro set with `& $voicePython -m scripts.preview_alina "$env:TEMP\AlinaNewSamples" --name "YourName"` using a new directory. This generator writes WAVs and CSV. Zira and the comparison page were prepared separately.

## Verification and reproducibility

The committed RC1 count was 3,313. The development run added 13 tests from the then-untracked `tests/test_phase3_audit.py`, giving 3,326. Both are historical. The current suite includes new ALINA and approval coverage.

**Verification incident.** My first standard run on the interactive desktop let two existing tests launch Notepad and invoke the pyttsx3 fallback. That violated the no-live-app and no-playback instructions. Actual audibility is unknown. Both reported a restored window and skipped before typing or saving. I left the window alone to protect its contents. Subsequent full runs used a Windows non-input desktop with a probe that stops the run if isolation fails. That desktop isolates windows. It does not independently mute audio. The suite's own live-window conditions apply.

Earlier checks exposed an uninitialized speech variable, a stale generated capability sheet, an outdated approval-event expectation and ten setup failures from missing Git environment values in disposable self-evolution repositories. The speech path and sheet were corrected, the event assertion now distinguishes expiration and the test repositories isolate their Git config. The isolated intermediate run had 12 failures across 3,345 tests. A later run stopped after 2,764 tests without a result. Neither run counts as a pass. The last branding pass also covered the mobile Google and file screens, build messages, API descriptions, remote errors and phone greeting. The final run began after those changes.

- Focused rerun passed 34 checks. Approval lifecycle and queue testing passed 7 checks. No-speech smoke passed 11/11. Python compilation, matrix consistency and whitespace checks passed.
- TypeScript checked 68 files with zero diagnostics using the main checkout's existing dependency directory mapped into the working tree for that process. PWA scripts passed Node syntax checks. App and manifest JSON parsed. No phone, packaged desktop or hosted website test.
- **Final strict-warnings gate passed** on the verified non-input desktop after the last code changes. 241 modules, 3,347 tests in 568.855 seconds, 3,344 passed, zero failures or errors, 3 environment skips, exit 0. The live Netflix model workflow and two real-window Notepad workflows were skipped by their existing conditions. The runner confirmed real config unchanged. It also flagged 12 recent failure histories, including a currently skipped case. Keep those under observation. A separate overlapping run on another isolated desktop also exited 0 in 606.994 seconds. Only the later start covered the final source throughout.
- The harness emits a Starlette TestClient deprecation warning and Tk scheduled-callback messages during teardown. Investigate both before packaging. The existing strict gate has a narrower scope than a warning-free process.

In a fresh PowerShell session, first run the path-selection block above. Use these commands for a disposable test root. The local helper starts `scripts/run_tests.py --strict-warnings` only after checking the non-input desktop. Its output stays in the newly created folder. Avoid the bare full runner on an interactive desktop.

```powershell
$check = Join-Path $env:TEMP ("AlinaCheck-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $check | Out-Null
Copy-Item 'F:\ALINA-Voice\review\verify.py' $check
$env:VAVE_STATE_ROOT = Join-Path $check 'state'
$env:VAVE_DATA_DIR = Join-Path $check 'data'
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
& $python -m compileall -q main.py assistant gui vave_gui.py scripts/preview_alina.py scripts/phase3_audit.py
& $python scripts/phase3_audit.py --check
& $python main.py --smoke-test --no-speech
& $python "$check\verify.py"
Get-Content "$check\verified.log" -Tail 20
```

## Files and proposed commit groups

`F:\ALINA-Voice\review\files.tsv` lists the 160 changed paths relative to the start of this task. There are 143 previously tracked files, 10 edits over existing audit work and 7 new files. The other four inherited audit files have no new content. Git status against RC1 also includes pre-existing edits and personal configuration. Review shared files by hunk. Keep settings, secrets, previews, models, generated logs, environments and runtime data out of Git.

| Order | Proposed change | Ownership |
|---|---|---|
| 1 | Reconcile Phase 3A.1 | Audit script, tracker, matrices and registry. Preserve original audit authorship |
| 2 | Migrate product identity | New `assistant/identity.py`, presentation strings, clients, showcase and window exclusions |
| 3 | Add style selection | New `assistant/personality.py`, prompt, command and session integration |
| 4 | Add optional local synthesis | New `assistant/local_voice.py` and `scripts/preview_alina.py`, engine portions of speech |
| 5 | Improve speech interaction | New `assistant/speech_text.py`, queue, mute, wake, cancellation and guard integration |
| 6 | Integrate settings and desktop | Settings defaults and transfer, GUI, lifecycle and timeout events |
| 7 | Record evidence | New `tests/test_alina.py` and this report, updated tests, README, capability sheet and handoff |

## Rollback

Exit ALINA normally and save any later edits separately. Keep this report open from the external review copy. Use the launch path-selection block in a fresh PowerShell session. The reverse patch was built against the original working files including the uncommitted audit, with normalized text line endings. This removes the seven additions and reverses this task's edits. A conflict means stop and compare the affected files. The dry run was checked. A disposable mirror was reversed and reapplied with a full content comparison. Reversing restores one pre-existing README trailing space, which can produce a Git warning. No rollback was applied to the worktree.

```powershell
$patch = 'F:\ALINA-Voice\review\ALINA.patch'
git apply -R --check -p2 $patch
if ($LASTEXITCODE -ne 0) { throw 'Stop and review overlapping edits' }
git apply -R -p2 $patch
if ($LASTEXITCODE -ne 0) { throw 'Review rollback status' }
git status --short
```

No configuration restoration is required for this implementation. If you later chose Kokoro, select system before rollback. Close that PowerShell session to drop the temporary environment setting. The external voice folder remains available for comparison. This procedure leaves profiles and the original environment in place.

## Readiness and next phase

| Area | Assessment |
|---|---|
| Identity | Ready for source review. Legacy packaging and artwork still need inspection |
| Conversation | Local trial ready. Generic empathy, weak teaching detail and overbroad capability denials remain |
| Female voice | Seven sets ready for audition. Selection and device playback pending |
| Offline use | Local text and file synthesis demonstrated. Use cached Whisper explicitly. Acoustic wake remains unreliable |
| Controlled cloud | Synthetic coverage only for this revision. Keep disabled pending credential and free-budget checks |
| Everyday personal use | Supervised trials only. No unattended execution recommendation |
| Production | Hold. Security, hardware, packaging and end-to-end evidence remain open |

**Owner decisions** — Choose a voice after listening, decide on local-only input and online permission, rotate exposed credentials (F-07 / DEF-01), back up the profile before the separate vault migration (DEF-02), and approve any future live device or hosted trial. Provide the original review if R-22 must be closed.

**Recommended Phase 3B** — Finish WP-3B.0A approval lifecycle trials, harden credential-bearing redirects in WP-3B.0B and address the DEF-20 fail-open self-evolution config read before enabling that workflow. Prioritize supervised recovery and blocked tools, then test wake, self-trigger rejection, interruption, real latency and representative end-to-end tasks. Record evidence in the [tracker](phase3/PHASE_3_TODO.md). Re-run the isolated gate after further code changes. Keep the release checkpoint pending review.
