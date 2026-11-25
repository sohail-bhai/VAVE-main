# Release runbook

How a release gets out the door, in order. Every step is runnable from
the repo root; nothing here needs a network beyond what the doctor and
the installer already touch.

## 0. Green before you build

```bash
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -q
```

~1,500 tests, about 210 s. Commit any fixes first; never build a red
tree.

**Eval gate:** run `python -m assistant.usefulness_eval` and require
**80% or better** before tagging. The doctor shows the same number -
`--doctor` must list the usefulness eval as `ok`, not `warn` - so a
stale or regressed score cannot slip into a release. Below 80%: look at
the failing cases in `data/usefulness_eval.json`, fix or honestly
reclassify, and re-run.

## 1. Build the app bundle

```bat
build.bat
```

Runs `python -m PyInstaller` (never the `pyinstaller.exe` shim — it can
exit 1 silently on this install) with `--collect-all chromadb
--collect-all openwakeword`, then prunes dead weight:

- `speech_recognition\pocketsphinx-data` — offline recognizer the app
  never configures; the pocketsphinx package is not installed.
- flac binaries for Linux/mac.
- `googleapiclient\discovery_cache\documents` except `calendar.v3.json`
  — only calendar v3 is used anywhere.

Expect `dist\TEJAS` around 570 MB. The remaining bulk is serving
features (playwright, cv2 for OCR, the chromadb rust binding,
onnxruntime), not waste — see `docs/roadmap-v2.md` R1.1.

## 2. Verify the bundle

```bat
dist\TEJAS\TEJAS.exe --doctor --json
```

Exit 0, **25 ok**, and exactly three expected warnings (system-Python
inside the bundle, credential key not yet created, no offline speech
recogniser). Anything else is a build regression — fix, don't ship.

Then one live command through the bundle, with Ollama running:

```bat
dist\TEJAS\TEJAS.exe --text "what time is it" --no-speech
```

## 3. Compile the installer

```bat
"C:\Users\shaik sohail ahmed\AppData\Local\Programs\Inno Setup 6\ISCC.exe" build\installer.iss
```

(Note the non-standard location; not Program Files.) Output:
`build\output\TEJAS-Setup.exe`, ~170 MB. Bump the version in
`build\installer.iss` before compiling if this is a tagged release.

## 4. Silent install / uninstall check

Needs a user at the machine (UAC prompt). Run manually:

```bat
build\output\TEJAS-Setup.exe /VERYSILENT /NORESTART
```

Confirm the Start-menu shortcut launches the dashboard, then uninstall
from Apps & Features and confirm `dist` data the user cares about
(`data\`, notes) is left alone per the installer's design.

## 5. Tag and record

```bash
git tag vX.Y.Z -m "one line: what this release is"
```

Record the bundle and installer sizes in the release's notes; the
`docs/roadmap-v2.md` build-log column is where the trend lives.
