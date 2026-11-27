@echo off
REM One-click TEJAS demo: prove life, taste the assistant, open the dashboard.
REM Everything here is safe to show: the smoke test stubs desktop side
REM effects, the text command needs no microphone, and the dashboard is
REM read-only until you ask it for something.
setlocal
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
  echo TEJAS needs its virtual environment first - see README.md Quickstart.
  pause
  exit /b 1
)

echo.
echo == 1/3 Smoke test: does the assistant start and route safely? ==
venv\Scripts\python.exe main.py --smoke-test
if errorlevel 1 (
  echo Smoke test failed. Fix that before showing anything else.
  pause
  exit /b 1
)

echo.
echo == 2/3 A taste of TEJAS in text, no microphone needed ==
venv\Scripts\python.exe main.py --text "what can you do" --no-speech --once

echo.
echo == 3/3 Opening the dashboard ==
venv\Scripts\python.exe main.py --gui

endlocal
