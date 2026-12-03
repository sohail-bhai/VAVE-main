# Release runbook

How a release gets out the door, in order. Every step is runnable from
the repo root; nothing here needs a network beyond what the doctor and
the installer already touch.

## 0. Green before you build

```bash
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -q
```

Record the test count and result for the release candidate.

**Eval gate.** Run `python -m assistant.usefulness_eval` on the release
candidate and record a score of **80% or better** before tagging.
The source checkout's doctor displays the latest recorded score. Check
the report timestamp against the candidate run. Review any failing
cases in `data/usefulness_eval.json` before rerunning.

## 1. Build the app bundle

```bat
build.bat --installer
```

Runs `python -m PyInstaller` (never the `pyinstaller.exe` shim — it can
exit 1 silently on this install) with `--collect-all chromadb
--collect-all openwakeword`, then prunes dead weight:

- `speech_recognition\pocketsphinx-data` — offline recognizer the app
  never configures; the pocketsphinx package is not installed.
- flac binaries for Linux/mac.
- `googleapiclient\discovery_cache\documents` except `calendar.v3.json`
  — only calendar v3 is used anywhere.

Expect `dist\VAVE` around 735 MB. The 2026-11-24 diet number was 572 MB;
local speech (faster-whisper, CTranslate2, PyAV) added about 160 MB since.
Installer about 199 MB. The installer reads this directory.
Running `build.bat` without arguments produces the standalone
`dist\VAVE` bundle. The remaining bulk is serving
features (playwright, cv2 for OCR, the chromadb rust binding,
onnxruntime), not waste — see `docs/roadmap-v2.md` R1.1.

## 2. Verify the bundle

```bat
dist\VAVE\VAVE.exe --doctor --json
```

Require exit 0 and zero failed checks. The gate runs both the runtime probes
and the deeper checkup in one report, so the exit code covers model routing,
the eval score, the journal, the test quarantine and the capability sheet as
well as the microphone and disk. `python scripts/coverage_report.py --fast`
also exits non-zero when a module falls under its coverage floor, and the
doctor reports the same finding. Record and review the warnings
against the VM setup, such as a credential key that is created on first
use or optional speech dependencies that are absent.

Then one live command through the bundle, with Ollama running:

```bat
dist\VAVE\VAVE.exe --text "what time is it" --no-speech
```

## 3. Compile the installer

```bat
"C:\Users\shaik sohail ahmed\AppData\Local\Programs\Inno Setup 6\ISCC.exe" build\installer.iss
```

(Note the non-standard location; not Program Files.) Output:
`build\output\VAVE-Setup.exe`, ~170 MB. For a tagged release, match
the version in `build\installer.iss` and `pyproject.toml` to the tag
and verify the packaged doctor reports that version.

## 4. Silent install / uninstall check

Per-user install (`PrivilegesRequired=lowest`): no UAC prompt, so the silent
cycle below runs unattended. Verified 2026-12-02: install, upgrade and
uninstall preserved `%LOCALAPPDATA%\VAVE` (settings and notes) and removed
all shortcuts. The installer never ships runtime state (`Excludes` in
`installer.iss`), so whatever step 2 wrote into `dist\VAVE\_internal`
stays out of `VAVE-Setup.exe`.

```bat
build\output\VAVE-Setup.exe /VERYSILENT /NORESTART
```

Confirm the Start-menu shortcut launches the dashboard. Use a synthetic
profile to check upgrade and uninstall preserve settings and notes.

See the [stabilization plan](stability-plan.md) for the crash recovery and
long-running checks.

## 5. Tag and record

```bash
git tag vX.Y.Z -m "one line: what this release is"
```

Record the bundle and installer sizes in the release's notes; the
`docs/roadmap-v2.md` build-log column is where the trend lives.
