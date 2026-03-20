@echo off
cd /d "%~dp0"

echo Starting ngrok...
start "ngrok" cmd /k "ngrok http 8000 --domain=nonseverable-unreproachably-mara.ngrok-free.dev"

echo Waiting for ngrok...
timeout /t 3 /nobreak > nul

echo Starting LINE Bot...
start "LINE Bot" cmd /k "py line_bot.py"

echo.
echo Bot-kun started!
