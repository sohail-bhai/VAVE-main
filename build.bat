@echo off
setlocal
REM Run from the project root. The existing installer expects dist\VAVE\.
REM Offline speech (faster-whisper, ctranslate2, av, tokenizers) and Piper
REM speech are left out of the base bundle and shipped as the optional Voice
REM pack (scripts\build_voice_pack.py -> dist\VAVE-Voice-Pack.zip).
set "BUNDLE_NAME=VAVE"
if /i "%~1"=="--installer" set "BUNDLE_NAME=VAVE"
if not "%~1"=="" if /i not "%~1"=="--installer" (
  echo Usage: build.bat [--installer]
  exit /b 2
)
REM One version everywhere (stability plan section 3): fail early on drift.
.\venv\Scripts\python.exe scripts\check_version.py
if errorlevel 1 exit /b %errorlevel%

REM Note: use `python -m PyInstaller`, not the pyinstaller.exe shim - the shim
REM can exit 1 silently on some installs.
.\venv\Scripts\python.exe -m PyInstaller ^
  --name "%BUNDLE_NAME%" --windowed ^
  --add-data "pyproject.toml;." ^
  --add-data "venv\Lib\site-packages\customtkinter;customtkinter/" ^
  --add-data "assistant;assistant/" ^
  --add-data "gui;gui/" ^
  --add-data "assets;assets/" ^
  --add-data "data\walkthroughs.json;data/" ^
  --add-data "docs\capabilities.md;docs/" ^
  --add-data "mobile\pwa;mobile\pwa" ^
  --collect-all chromadb ^
  --collect-all openwakeword ^
  --exclude-module faster_whisper ^
  --exclude-module ctranslate2 ^
  --exclude-module av ^
  --exclude-module tokenizers ^
  --exclude-module piper ^
  --exclude-module piper_phonemize ^
  --hidden-import pystray._win32 ^
  --icon "assets\icon.ico" ^
  --noconfirm ^
  vave_gui.py
if errorlevel 1 exit /b %errorlevel%

REM Diet: prune data the product never reads.
REM - pocketsphinx-data (38 MB): the offline Sphinx recognizer; the app only
REM   ever configures faster-whisper or Google, and the pocketsphinx package
REM   is not even installed.
REM - flac binaries for Linux/mac: this is a Windows build.
REM - Google's discovery cache ships 598 service documents (102 MB); only
REM   calendar v3 is used, and with its static doc present `build()` never
REM   needs the rest.
set "PRUNE=dist\%BUNDLE_NAME%\_internal"
if exist "%PRUNE%\speech_recognition\pocketsphinx-data" rmdir /s /q "%PRUNE%\speech_recognition\pocketsphinx-data"
if exist "%PRUNE%\speech_recognition\flac-linux-x86" del /q "%PRUNE%\speech_recognition\flac-linux-x86"
if exist "%PRUNE%\speech_recognition\flac-linux-x86_64" del /q "%PRUNE%\speech_recognition\flac-linux-x86_64"
if exist "%PRUNE%\speech_recognition\flac-mac" del /q "%PRUNE%\speech_recognition\flac-mac"
if exist "%PRUNE%\googleapiclient\discovery_cache\documents" (
  for %%f in ("%PRUNE%\googleapiclient\discovery_cache\documents\*.json") do (
    if /i not "%%~nxf"=="calendar.v3.json" del /q "%%f"
  )
)
echo.
echo Built dist\%BUNDLE_NAME%\%BUNDLE_NAME%.exe
exit /b 0
