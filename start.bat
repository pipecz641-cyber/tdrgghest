@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul
if errorlevel 1 set PY=py
%PY% --version >nul 2>nul
if errorlevel 1 goto nopy
if exist token.txt goto run
set /p TOKEN=Paste bot token from BotFather and press Enter: 
>token.txt echo %TOKEN%
:run
%PY% -m pip install -r requirements.txt
%PY% app.py
pause
exit /b
:nopy
echo Python not found. Install Python 3.10+ from python.org and tick "Add python.exe to PATH".
pause
