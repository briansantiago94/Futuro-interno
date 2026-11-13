@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
if errorlevel 1 echo La instalacion no se completo. Registro: %TEMP%\Futuro-Fichador-instalacion-error.txt
pause
