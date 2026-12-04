@echo off
rem One-click release builder: tests + mod VPK + PyInstaller bridge + build\tongyi-players.zip
rem KEEP PURE ASCII (cmd.exe parses .bat byte by byte).
setlocal
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m PyInstaller --version >nul 2>&1
  if not errorlevel 1 set "PY=.venv\Scripts\python.exe"
)

"%PY%" scripts\build_all.py %*
set "CODE=%ERRORLEVEL%"

rem Pause only when double-clicked with no arguments (Explorer runs cmd /c ""path"").
if "%~1"=="" (
  echo %cmdcmdline% | find /i "/c" >nul
  if not errorlevel 1 pause
)

exit /b %CODE%
