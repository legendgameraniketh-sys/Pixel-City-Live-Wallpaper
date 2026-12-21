@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First start: preparing PIXEL CITY. This needs the internet once.
  py -3.12 -m venv .venv || goto :failed
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :failed
)
start "" ".venv\Scripts\pythonw.exe" -m pixel_city %*
exit /b 0
:failed
echo Setup failed. See README.md, section Troubleshooting.
pause
exit /b 1
