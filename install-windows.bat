@echo off
rem Installs ASCII Eye for the current user and starts it. No admin rights, no existing Python needed.
rem Everything goes into %LOCALAPPDATA%\AsciiEye. Run it again to update.
setlocal
title ASCII Eye
set "REPO=mqtlock/ascii-eye"
set "PYTHON=3.14.11"
set "APP=%LOCALAPPDATA%\AsciiEye"

echo Installing ASCII Eye. This takes about a minute.
powershell -NoProfile -Command "Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like \"$env:LOCALAPPDATA\AsciiEye\*\" } | Stop-Process -Force"
if not exist "%APP%" mkdir "%APP%" || goto failed

if not exist "%APP%\python\pythonw.exe" (
  echo   Downloading Python...
  curl -fsSL -o "%APP%\python.zip" "https://www.nuget.org/api/v2/package/python/%PYTHON%" || goto failed
  tar -xf "%APP%\python.zip" -C "%APP%" tools || goto failed
  move "%APP%\tools" "%APP%\python" >nul || goto failed
  del "%APP%\python.zip"
)

if exist "%~dp0eye.py" (
  copy /y "%~dp0*.py" "%APP%" >nul || goto failed
  copy /y "%~dp0requirements.txt" "%APP%" >nul || goto failed
) else (
  echo   Downloading ASCII Eye...
  curl -fsSL -o "%APP%\app.zip" "https://github.com/%REPO%/archive/refs/heads/main.zip" || goto failed
  tar -xf "%APP%\app.zip" -C "%APP%" --strip-components=1 || goto failed
  del "%APP%\app.zip"
)

echo   Installing numpy and Pillow...
"%APP%\python\python.exe" -m pip install -q --disable-pip-version-check --no-warn-script-location -r "%APP%\requirements.txt" || goto failed

powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Programs') + '\ASCII Eye.lnk'); $s.TargetPath = \"$env:LOCALAPPDATA\AsciiEye\python\pythonw.exe\"; $s.Arguments = 'wallpaper_windows.py'; $s.WorkingDirectory = \"$env:LOCALAPPDATA\AsciiEye\"; $s.Save()" || goto failed

start "" /d "%APP%" "%APP%\python\pythonw.exe" wallpaper_windows.py
echo.
echo Done. The eye appears in a few seconds.
echo Its icon near the clock has Pause, Start at Login and Quit. Start it again from the Start menu.
if not defined CI pause
exit /b 0

:failed
echo.
echo Something went wrong. Check your internet connection, then run this file again.
if not defined CI pause
exit /b 1
