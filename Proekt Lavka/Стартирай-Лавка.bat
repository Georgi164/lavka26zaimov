@echo off
setlocal
cd /d "%~dp0"
title Лавка - училищна столова

if not exist ".venv\Scripts\python.exe" goto setup
goto run

:setup
where py >nul 2>&1
if errorlevel 1 goto missing_python
echo Настройвам Лавка за първи старт. Това се прави само веднъж.
py -3 -m venv .venv
if errorlevel 1 goto setup_failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto setup_failed

:run
echo Стартирам Лавка...
start "Лавка сървър" /b ".venv\Scripts\python.exe" app.py
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:5000"
exit /b 0

:missing_python
echo Не е намерен Python на този компютър.
echo За първоначална настройка е нужен Python 3 от python.org.
pause
exit /b 1

:setup_failed
echo Настройката не успя. Провери интернет връзката и опитай отново.
pause
exit /b 1
