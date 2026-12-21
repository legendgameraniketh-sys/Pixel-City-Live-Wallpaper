@echo off
rem Setup.bat: prepares PIXEL CITY and adds it to the Start menu.   Setup.bat remove: takes that away again.
cd /d "%~dp0"
if /i "%~1"=="remove" goto :remove
if not exist ".venv\Scripts\python.exe" (
  echo Preparing PIXEL CITY. This needs the internet once.
  py -3.12 -m venv .venv || goto :failed
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :failed
".venv\Scripts\python.exe" -m pixel_city --install || goto :failed
echo.
echo Done. Look for "PIXEL CITY" and "PIXEL CITY Wallpaper" in the Start menu.
pause
exit /b 0
:remove
".venv\Scripts\python.exe" -m pixel_city --uninstall || goto :failed
echo Removed from the Start menu and from Windows startup. Your worlds are still in the saves folder.
pause
exit /b 0
:failed
echo That did not work. See README.md, section Troubleshooting.
pause
exit /b 1
