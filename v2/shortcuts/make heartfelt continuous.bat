@echo off
rem Makes a video for heartfeltrecitations with continuous footage.
rem Copy this file and change the command below for other accounts/options.
title Quran TikTok generator - heartfeltrecitations
cd /d "%~dp0.."
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=py"

:again
"%PY%" -m qtg make --random --continuous --account heartfeltrecitations
echo.
echo Press any key to make another video, or close this window.
pause >nul
goto again
