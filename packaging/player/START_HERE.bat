@echo off
rem ============================================================
rem  Tongyi (deadlock-tongyi) - one-time setup  (run this ONCE, then just play)
rem
rem  What it does:
rem    1. builds the Steam launch option for THIS folder
rem       (the path differs per machine, so it must be generated here)
rem    2. copies it to the clipboard as Unicode (safe for Chinese paths
rem       and special characters like spaces, &, (), !)
rem    3. prints the 3 steps you have to do by hand
rem
rem  KEEP PURE ASCII + CRLF, and avoid multi-line if (...) blocks so
rem  folder names containing parentheses never break cmd.exe parsing.
rem ============================================================
setlocal DisableDelayedExpansion
cd /d "%~dp0"
title Tongyi setup

set "LAUNCH=%~dp0tongyi-launch.exe"
if exist "%LAUNCH%" goto :exe_ok

echo.
echo [ERROR] tongyi-launch.exe was not found next to this file.
echo.
echo   Common causes:
echo     1. You opened START_HERE.bat directly inside the ZIP preview.
echo        Please extract the WHOLE zip to a normal folder first.
echo     2. Antivirus - Windows Defender / Huorong / 360 - quarantined
echo        tongyi-launch.exe by mistake. Add this folder to exclusions
echo        and extract the zip again.
echo.
pause
exit /b 1

:exe_ok
echo.
echo ============================================================
echo  Tongyi setup  -  one time only  (v0.4.4)
echo ============================================================
echo.
echo STEP 1  Steam launch option (copied to your clipboard)
echo.
echo   Paste this line into:
echo      Steam / Library / right-click Deadlock / Properties
echo      / Launch Options
echo.
echo   "%LAUNCH%" %%command%%
echo.
echo   IMPORTANT: If you ALREADY have Steam launch options (e.g. -novid -high),
echo   put Tongyi FIRST and keep your old options AFTER %%command%%:
echo      "%LAUNCH%" %%command%% -novid -high
echo.
echo   (Path is generated for this folder: "%~dp0")
echo.
echo STEP 2  API key
echo.
echo   Start the game via DMM (Launch Modded). On first run without an
echo   API key, Tongyi will automatically open the settings page in your
echo   browser:
echo      http://localhost:8791/settings
echo   (If port 8791 is busy, Tongyi auto-switches to 8792 or 8793.)
echo   Paste your own DeepSeek API key and save. It is stored on
echo   this PC only and is never shared.
echo   Get a key at: https://platform.deepseek.com
echo.
echo STEP 3  Play
echo.
echo   From now on just press Launch Modded / Play. The translation
echo   bridge starts with the game and closes when you quit.
echo   In game, the dot next to the chat box shows status:
echo     green  = connected and ready
echo     yellow = bridge connected, check API key / balance at :8791/settings
echo     red    = bridge not connected (check Steam Launch Options / logs)
echo.
echo ------------------------------------------------------------
echo  Notes
echo    - Nothing here runs in the background or at boot.
echo    - If you move this folder later, run START_HERE.bat again.
echo    - To remove Tongyi later: clear the Steam launch option
echo      and delete this folder.
echo    - Logs: %%APPDATA%%\deadlock-tongyi\logs\launcher.log
echo    - Full guide (Chinese): see README-zh.txt next to this file.
echo ------------------------------------------------------------
echo.

powershell -NoProfile -NonInteractive -Command "$p = Join-Path (Get-Location).Path 'tongyi-launch.exe'; $line = [char]34 + $p + [char]34 + ' %%command%%'; Set-Clipboard -Value $line" >nul 2>&1
if not errorlevel 1 goto :clip_ok

echo "%LAUNCH%" %%command%%| clip >nul 2>&1
if not errorlevel 1 goto :clip_ok

echo [WARN] Could not write the clipboard - please copy the line
echo        under STEP 1 above by hand.
goto :done

:clip_ok
echo Copied the launch option to your clipboard. Press any key to
echo close this window.

:done
echo.
pause
endlocal
