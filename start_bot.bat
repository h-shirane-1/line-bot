@echo off
cd /d "%~dp0"
echo LINE Claude Bot starting...
echo Do NOT close this window.
echo Press Ctrl+C to stop the bot.
echo.
py -m pip install flask line-bot-sdk anthropic -q
py line_bot.py
pause
