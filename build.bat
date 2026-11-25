@echo off
REM Build the packaged desktop app into dist\TEJAS\.
REM Run from the project root: build.bat
REM Note: use `python -m PyInstaller`, not the pyinstaller.exe shim - the shim
REM can exit 1 silently on some installs.
.\venv\Scripts\python.exe -m PyInstaller ^
  --name TEJAS --windowed ^
  --add-data "venv\Lib\site-packages\customtkinter;customtkinter/" ^
  --add-data "assistant;assistant/" ^
  --add-data "gui;gui/" ^
  --add-data "assets;assets/" ^
  --add-data "data\walkthroughs.json;data/" ^
  --collect-all chromadb ^
  --collect-all openwakeword ^
  --hidden-import pystray._win32 ^
  --icon "assets\icon.ico" ^
  --noconfirm ^
  tejas_gui.py

REM Diet: prune data the product never reads.
REM - pocketsphinx-data (38 MB): the offline Sphinx recognizer; the app only
REM   ever configures faster-whisper or Google, and the pocketsphinx package
REM   is not even installed.
REM - flac binaries for Linux/mac: this is a Windows build.
REM - Google's discovery cache ships 598 service documents (102 MB); only
REM   calendar v3 is used, and with its static doc present `build()` never
REM   needs the rest.
set PRUNE=dist\TEJAS\_internal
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
echo Done. Now compile the installer:
echo   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" build\installer.iss
