@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desktop = [Environment]::GetFolderPath('Desktop'); $name = 'YT ' + [char]0x97F3 + [char]0x6A02 + [char]0x4E0B + [char]0x8F09 + [char]0x5668 + '.lnk'; $lnk = $ws.CreateShortcut((Join-Path $desktop $name)); $base = '%~dp0'.TrimEnd('\'); $q = [char]34; $lnk.TargetPath = Join-Path $base '.venv\Scripts\pythonw.exe'; $lnk.Arguments = $q + (Join-Path $base 'app.py') + $q; $lnk.WorkingDirectory = $base; $lnk.Description = 'YouTube MP3 / MP4 Downloader'; $lnk.IconLocation = 'shell32.dll,116'; $lnk.Save(); Write-Host 'Desktop shortcut created successfully!'"
pause
