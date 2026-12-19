@echo off
setlocal
title Stim Link - PC
cd /d "%~dp0"
where python >nul 2>&1 || goto :missing
where ffmpeg >nul 2>&1 || goto :missing
if not exist "nuld-av\tools\psvpack.exe" goto :missing
echo Stim Link  ^|  PC a PlayStation 2
echo Deja abierta esta ventana mientras juegas. Ctrl+C para salir.
python -u "link\server\link.py" --client 192.168.10.2 %*
set "stim_rc=%errorlevel%"
if not "%stim_rc%"=="0" pause
exit /b %stim_rc%
:missing
echo Faltan Python, FFmpeg o psvpack.exe. Revisa README.md.
pause
exit /b 1