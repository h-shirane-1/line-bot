@echo off
echo Bot-kun のスタートアップ登録をします...

set STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
set TARGET=%~dp0start_all.bat

echo スタートアップフォルダにショートカットを作成中...

powershell -Command "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut('%STARTUP%\BotKun.lnk'); $sc.TargetPath = '%TARGET%'; $sc.WorkingDirectory = '%~dp0'; $sc.WindowStyle = 1; $sc.Save()"

echo.
echo 完了！次回からPC起動時にBot-kunが自動で立ち上がります。
pause
