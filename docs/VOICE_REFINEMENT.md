# ALINA listening trial · 24 December 2026

**Start with the [offline listening room](file:///F:/ALINA-Voice/previews/compare.html).** First compare original and refined Heart blind. Then compare refined Heart with E and C. Try the greeting and excited line for name pronunciation, reassurance for warmth, and the long paragraph for fatigue. Use the written vs spoken tab to hear what text preparation changes. A favourite records a listening preference only. The application keeps its previous settings.

**Recommendation pending listening** — Retain Kokoro af_heart as the reference and use its adaptive delivery for the first trial. E keeps 90% Heart and scored well on the transcription proxy. A listener must decide whether E actually sounds better. Avoid switching voices between confirmations and conversation until the identity change has been assessed. Pocket's low streaming delay merits a separate experiment if a different voice wins. Neither external engine is active in ALINA.

## What was causing the mechanical delivery

The previous path redacted the answer, published it to the GUI, applied an audio formatter, grouped sentences around 150 characters and synthesized each group at one speed. The worker waits for a whole WAV, then waits for its duration plus 50 ms before generating the next. Each new inference can add a pause and reset phrasing. It does not splice overlapping audio or stream text tokens. Short scripts mostly fit a single group. For these, the more likely constraints were written language, fixed pacing and the model itself.

- The old formatter could flatten paragraph breaks, strip characters from identifiers, turn part of a timestamp into “o'clock” and cut a condition at a character limit. Uniform treatment of a warning, a joke and a technical answer gave the model little direction.
- The installed Kokoro 0.6.1 ONNX graph accepts floating speed and a style vector. It has no token timing output. Sentence and clause pause options act at **model batch joins** here. Inside a short utterance, punctuation and the model control pauses. It cannot directly follow emotional instructions, set individual word emphasis or guarantee name pronunciation. The US tokenizer rendered the first name as `/sˈoʊheɪl/`. No guessed pronunciation override was applied.
- No evidence of a sample-rate mismatch, clipping or aggressive normalization in the controlled baseline. Heart remained mono 24 kHz, with median threshold-based leading and trailing quiet of 32 and 71 ms. Refined Heart measured 42 and 78 ms. Endpoints alone cannot prove that an ending sounds natural. The old sample generation did not apply automatic loudness normalization.
- Windows audio hardware, room acoustics and the physical output path were outside this trial. A real listener is needed to assess warmth, emphasis, naturalness, consistency, sarcasm, audible joins and clarity.

## Revised path

`assistant/speech.py` still redacts before publishing, keeps the GUI text, checks origin and quiet mode, and queues speech with the existing cancellation generation. `assistant/speech_text.py` builds a separate spoken version. `assistant/delivery.py` uses deterministic text cues. No model call, random filler, fake breath, pitch shift, time stretching or new online permission was added.

The formatter contracts a small set of unambiguous opening phrases, removes selected formal introductions, preserves existing reactions, adds phrase punctuation and expands selected dates, currency, units, file extensions and acronyms. It leaves most number pronunciation to the engine. It retains timestamps and avoids splitting initials and titles. Short turns stay together up to roughly 220 characters. Longer ones prefer sentence and clause ends. The model handles unsplittable passages. A very long critical or numeric message directs the listener to the full GUI answer rather than speaking an incomplete condition. Long general answers can end after a complete sentence. Code and links still refer to the screen. Protection is heuristic, not a formal meaning guarantee. Confirm any consequential operation against the visible text.

Adaptive Kokoro uses the profile multiplier on top of the selected rate, bounded to 0.6–1.6. It attenuates peaks above 0.97 as needed without boosting quiet speech. The raw reference uses the previous synthesis arguments. The existing preview generator retains its six stock voices. Piper, system and Edge get the separate text preparation with their previous engine controls. The system fallback, offline checks and interruption handling remain in place.

| Cue | Speed multiplier | Sentence / clause pause at batch joins, ms |
|---|---:|---:|
| Friendly | 0.98 | 240 / 100 |
| Casual | 1.02 | 220 / 90 |
| Playful | 1.04 | 260 / 110 |
| Excited | 1.07 | 190 / 80 |
| Thoughtful | 0.95 | 310 / 130 |
| Explanatory | 0.97 | 270 / 120 |
| Reassuring | 0.92 | 320 / 140 |
| Serious | 0.96 | 280 / 120 |
| Quick confirmation | 1.06 | 180 / 80 |
| Technical | 0.94 | 280 / 130 |

## Controlled listening and blends

The ten supplied scripts were passed verbatim with line wraps joined by spaces. This isolates engine, rate and style effects. Four additional pairs compare written and prepared text using the same Heart voice. The confirmation pair retains the original wording. All 98 files are synthetic. The comparison page uses separate, gain-matched copies at −23.05 integrated LUFS within 0.06 LU. A conservative target was set using fourfold oversampled peaks. No compressor, trimming, resampling of listening files or WAV mixing. No raw sample reached the clipping threshold. Very short speech and timbre differences can still change perceived loudness.

Kokoro's `get_voice_style` returned float tables of shape `(510, 1, 256)`. Its `create` method accepted a NumPy style table directly. The graph selects a row by token length, so the implementation averages corresponding rows in the native coordinate space with weights normalized to sum to one. It checks shape and finite values and casts the result to float32. Unit-length normalization would change the learned scale. All five tables synthesized all ten clips. Heart's median row cosine was 0.779 with Bella, 0.663 with Sarah and 0.496 with Nicole. E uses the closest measured secondary style in a small proportion. Embedding similarity is not a perceptual rating.

### Measured comparison

Windows, Core i5-13420H, 12 logical processors, 15.71 GiB RAM, RTX 3050 Laptop with 4,096 MiB VRAM and 3,743 MiB initially free. CPU synthesis throughout. Warm medians exclude the greeting for each variant. Scripts 2–10 were measured once each. Kokoro variants shared a single model and were interleaved in fixed order. Results include file writing. Real-time factor is wall time divided by audio duration, so lower is faster. CPU time sums multiple cores. Recognition differences are insertions, deletions and substitutions across 120 normalized reference words.

| Candidate | Warm s | RTF | CPU s | Long audio s | Word differences |
|---|---:|---:|---:|---:|---:|
| Heart original | 1.282 | .336 | 10.19 | 8.77 | 3 |
| Heart refined | 1.422 | .353 | 11.28 | 9.09 | 4 |
| A · 80 Heart / 20 Bella | 1.316 | .343 | 10.47 | 9.13 | 4 |
| B · 70 Heart / 30 Nicole | 1.523 | .344 | 12.13 | 10.01 | 5 |
| C · 85 Heart / 15 Sarah | 1.469 | .356 | 11.59 | 9.07 | 3 |
| D · 60 Heart / 25 Bella / 15 Nicole | 1.402 | .360 | 11.13 | 9.54 | 6 |
| E · 90 Heart / 10 Bella | 1.358 | .347 | 10.77 | 9.07 | 3 |
| Pocket TTS Cosette | 1.668 | .441 | 2.58 | 7.52 | 4 |
| Supertonic 3 F1 | 1.747 | .340 | 10.70 | 10.80 | 5 |

Local Whisper base.en int8, beam 3, transcribed all 90 controlled WAVs. Every long clip expanded “idea's” to “idea is” in transcription, accounting for two differences each with no other long-line word errors. Every quick confirmation matched. Name differences affected refined Heart and A on the excited line, B and Supertonic on both named lines, and D on the excited line. Original, C and E had no name mismatch. Pocket's recognizer output omitted “Hmm” and changed “we agreed” to “we'd agreed”. These can be recognition errors. Do not treat the scores as human listening results.

### Timing, reliability and contention

| Engine | Cached assets, fresh process load s | First greeting generation s | Warm first buffer s | Peak working set MiB | Native Hz |
|---|---:|---:|---:|---:|---:|
| Kokoro int8 | 1.583 | 1.055 | 1.282 original / 1.422 refined | 486 | 24,000 |
| Pocket | 7.048 | 1.161 | .172 | 988 | 24,000 |
| Supertonic | 1.413 | 1.047 | 1.747 | 522 | 44,100 |

Load includes Python imports after the timer starts, excluding model downloads and interpreter startup. Kokoro and Supertonic used whole files, so their first playable buffer was the completed WAV. Refined Heart added 140 ms to the median. The quick line took 412 ms against 401 ms and the long line 2.941 s against 2.824 s. No acoustic time-to-first-sound measurement was attempted.

Pocket yielded 456 chunks across ten clips. The worst inter-chunk gap was 135 ms. In a second streaming run warm first chunk was 93 ms and first chunk crossing absolute amplitude .003 arrived at 205 ms median. No cumulative buffer starvation in the simulated consumer. That is a limited replay calculation, not device validation. Pocket's stop event ended five streams in 17–27 ms with one additional queued chunk each. ALINA's mocked interruption woke a waiting consumer in 0.080 ms median and 0.124 ms p95 over 100 trials. This measures cancellation signalling. It cannot interrupt an active Kokoro ONNX call or measure speaker silence.

In a separate loopback qwen2.5:3b trial with a synthetic prompt, 55 generated tokens and 2,048 context, total GPU memory was 106 MiB before and after loading Kokoro and 2,179 MiB with Ollama resident. No additional GPU allocation was visible in samples for either CPU alternative. Two concurrent trials per engine gave these wall times. Supertonic and Pocket here returned arrays without writing a file. System load varied and the regression suite overlapped parts of benchmarking.

| Engine | Speech alone s | Speech concurrent s | Chat alone s | Chat concurrent s |
|---|---:|---:|---:|---:|
| Heart refined | 1.657 | 1.604 / 1.448 | 1.049 | 1.092 / 1.067 |
| Supertonic | 1.008 | 1.377 / 1.419 | 1.041 | 1.037 / 1.097 |
| Pocket | 1.183 | 1.438 / 1.452 | .895 | .878 / .902 |

The sample is too small to infer an acceleration. All three coexisted with the local model. Pocket showed the strongest streaming case, while Kokoro preserved voice identity and simple deployment.

## Engine research and selection

Official project documentation and public repository metadata checked on 24 December 2026. Push dates below are activity indicators only. All candidates are locally runnable in principle after their required assets are cached. Only the first three rows have measured Windows performance here. Timings for other engines are vendor claims on other systems where indicated. Missing first-buffer, Windows or memory figures remain unknown. No recordings were supplied for cloning.

| Engine and source | Voice, emotion and latency | Local deployment, licensing and maintenance |
|---|---|---|
| [Kokoro 82M](https://huggingface.co/hexgrad/Kokoro-82M) / [ONNX](https://github.com/thewh1teagle/kokoro-onnx) | Consistent named stock styles, floating rate and punctuation. File-based app path. No direct emotional directions. | About 121 MB for int8 model and style pack. Windows Python 3.13.7, CPU. Apache 2.0 weights and MIT wrapper. Preserve phonemizer and eSpeak notices in packaging review. Wrapper push 2026-12-15. |
| **[Pocket TTS](https://github.com/kyutai-labs/pocket-tts)** | Streamed dialogue, built-in styles and stochastic phrasing. The project cites roughly 200 ms to the first chunk. Cosette tested. Voice accuracy needs listening. | 100M class, about 225 MB of main cached assets. Windows Python 3.12, four Torch CPU threads. Library 4.0.1 with Torch 2.16.0. Tokenizers 1.0.0 lacked the expected vocabulary method, so this isolated environment pins 0.22.2. MIT code, [non-cloning weights under CC BY 4.0](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning). Repository push 2026-12-18. |
| **[Supertonic 3](https://huggingface.co/Supertone/supertonic-3)** | Five stock female presets, F1 tested at speed 1 and eight steps. CPU-friendly, controllable speed and silence. Full arrays in this trial. No emotional labels tested. | About 99M, 404 MB cache. Windows Python 3.12, four ONNX threads. [Python package](https://pypi.org/project/supertonic/) 1.3.1, MIT code, [OpenRAIL-M weights](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE). The [wrapper repository](https://github.com/supertone-inc/supertonic-py) and original examples were archived, last push 2026-09-09. Maintenance risk. |
| [Chatterbox](https://github.com/resemble-ai/chatterbox) | Nano 110M and Turbo 350M offer paralinguistic cues. Nano claims 3× real time on eight CPU cores. No first-buffer or matching female stock identity verified here. | Promising third option. Upstream tests pinned Python 3.11 on Debian. Native Windows footprint and Ollama contention uncertain. Prefer isolated evaluation if stock voice terms are confirmed. MIT, upstream push 2026-11-04. |
| [Orpheus](https://github.com/canopyai/Orpheus-TTS) | Expressive conversational cues, Tara and Leah among preset speakers. Project reports `200 ms streaming latency. | [3B weights](https://huggingface.co/canopylabs/orpheus-3b-0.1-ft) alone would need about 6 GB at two bytes per parameter, before cache and decoder. vLLM dependencies and 4 GiB GPU make the standard path a poor fit alongside Ollama. Apache 2.0, push 2025-12-05. |
| [StyleTTS2](https://github.com/yl4579/StyleTTS2) | Diffusion style control and a female [LJSpeech checkpoint](https://huggingface.co/yl4579/StyleTTS2-LJSpeech/tree/main) around 750 MB. Streaming is experimental in a separate implementation. | Research notebooks, additional Windows phonemizer setup. No reliable CPU, first-buffer or shared VRAM estimate from the reviewed path. MIT repository, separate GPL dependency and pretrained voice-use conditions. Push 2024-08-10. |
| [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) | 0.6B and 1.7B CustomVoice stock timbres, including female options. 1.7B adds instruction control. Family advertises streaming as low as 97 ms. | Approximate two-byte parameter floors 1.2 / 3.4 GB before tokenizer, runtime and cache. Upstream recommends isolated Python 3.12, CUDA acceleration complicates Windows deployment. 1.7B cannot comfortably share this GPU. 0.6B has less style control. Apache 2.0, push 2026-03-17. |
| [Dia 1.6B](https://github.com/nari-labs/dia) | Dialogue and nonverbal tags. Generated identity varies without conditioning or a fixed seed. No consistent stock female selection established. | Upstream reports about 4.4 GB half precision on RTX 4090 and 1.3–2.2× real time depending on compilation. GPU-focused Torch/CUDA 12.6 path exceeds practical shared memory. No native Windows streaming test. Apache 2.0, push 2025-11-19. |

Pocket examples are synthesized from Kyutai's supplied Cosette preset, sourced from Meta's Expresso `ex04-ex02_confused_001_channel1_499s` via the [stock voice catalogue](https://huggingface.co/kyutai/tts-voices), [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). This is a private, non-commercial comparison. The speech uses new scripts and a fixed loudness adjustment. Credit Kyutai for the [model](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No cloning of a named person, external speech API, paid inference or cloud rewriting. Do not package these assets without reviewing redistribution requirements.

## Listening, integration and rollback

- `F:\ALINA-Voice\previews\compare.html` opens the new listening room. `original-seven.html` preserves the previous page. No autoplay. Select a pair before blind mode or choose Random pair. Rate each attribute from 1 to 5. Reveal before exporting JSON. Local browser storage depends on file-URL support. Export before closing if the scores matter.
- `F:\ALINA-Voice\conversation` holds raw WAVs, `matched` playback WAVs, metrics in `measurements.csv`, the local scripts and isolated environments. `levels.json` includes all 98 files. No generated speech, dependencies or models belong in Git. Do not distribute personalized clips.
- To use a chosen Kokoro voice, run the following from PowerShell. This launches the interactive app only when you choose to do so. Select Settings → General → Voice, personality and listening → Kokoro. Choose `af_heart` for adaptive Heart or `alina_a` through `alina_e` for blends. Selecting a voice in the comparison page has no effect on these settings. No alternative runtime is required by the app.

```powershell
Set-Location -LiteralPath "$HOME\.deepai-code\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636"
$env:ALINA_VOICE_PACK = 'F:\ALINA-Voice'
& 'F:\ALINA-Voice\runtime\Scripts\python.exe' .\vave_gui.py
```

The original direct synthesis path remains available through `assistant.local_voice.synthesize(..., adaptive=False)`. Runtime Kokoro now opts into adaptive delivery. To restore the previous speech implementation, first choose a stock voice if a blend was saved, exit ALINA and preserve any later edits. Use the reviewed worktree above. The following patch covers only this phase, including this document. It preserves prior uncommitted ALINA changes.

```powershell
$trial = 'F:\ALINA-Voice\conversation'
git apply -R --check -p2 "$trial\speech.patch"
if ($LASTEXITCODE -ne 0) { throw 'Stop and compare overlapping edits' }
git apply -R -p2 "$trial\speech.patch"
if ($LASTEXITCODE -ne 0) { throw 'Review rollback status' }
Copy-Item 'F:\ALINA-Voice\previews\original-seven.html' 'F:\ALINA-Voice\previews\compare.html'
git status --short
```

The external runtime and comparison files remain separate. No personal setting was changed. To revert the earlier identity migration too, first undo this phase and consult the previous review package separately.

## Verification

The new tests cover protected wording, identifiers, dates and numbers, deterministic delivery, punctuation boundaries, long-message handling, blend alignment, invalid shapes, native rate, attenuation and baseline behavior. The three focused modules passed 39 tests. A simulated DOM with fake audio checked all 98 links, navigation, hidden voice selectors, ratings, favourites, exclusive playback and replay. No browser or physical audio quality was tested.

The final isolated strict-warnings gate ran 3,353 tests across 242 modules in 595.745 seconds with 3,350 passes, no failures or errors and three existing live-environment skips (two Notepad workflows and one Netflix model workflow). The runner reported 12 historical flaky entries. The Starlette compatibility warning and Tk teardown messages remain outside the strict ResourceWarning check. Preflight hashes for both checkout settings and the local override matched after testing. An additional synthetic callback check verified unchanged GUI wording, prepared audio text and local speech suppression for mobile replies. Python compilation and Git whitespace checks passed. The seven-file patch passed a reverse dry run and a round trip on a disposable mirror. Nothing was staged, committed or pushed.

The external `conversation\gate` harness checks a non-input desktop before running, supplies a dummy SDL backend, intercepts WinSound, blocks physical speech and microphone entry points for the test child, and rejects common live app launches. Its test data, page scripts and logs remain external. The harness covers the tested paths and should be reviewed before using it for unrelated workflows. No automatic listening, physical playback or microphone trial was performed.
