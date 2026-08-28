@echo off
chcp 65001 >nul
rem 求职投递助手 · 本地服务（后台静默启动，无命令提示符窗口，日志写 server.log）
cd /d "%~dp0"
powershell -NoProfile -WindowStyle Hidden -Command "$py = (Get-ChildItem 'E:\Program Files\Tencent\Marvis\MarvisAgent' -Recurse -Filter python.exe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'runtime\\python311\\python\.exe$' } | Sort-Object FullName -Descending | Select-Object -First 1).FullName; if (-not $py) { $py = 'E:\Program Files\Tencent\Marvis\MarvisAgent\1.0.1100.522\runtime\python311\python.exe' }; Start-Process -FilePath $py -ArgumentList 'server.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden -RedirectStandardOutput '%~dp0server.log' -RedirectStandardError '%~dp0server_err.log'"
exit
