@echo off
setlocal
title Jarvis - servidor local
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo O ambiente Python do projeto nao foi encontrado em .venv.
    echo Crie-o com: py -3 -m venv .venv
    echo Depois instale as dependencias com: .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

"%PYTHON%" -m jarvis.launcher
set "EXIT_CODE=%ERRORLEVEL%"
echo.
echo O processo do Jarvis terminou com codigo %EXIT_CODE%.
pause
exit /b %EXIT_CODE%
