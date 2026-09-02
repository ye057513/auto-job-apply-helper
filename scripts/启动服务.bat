@echo off
chcp 65001 >nul
rem 求职投递助手 · 本地服务（后台静默启动，无命令提示符窗口，日志写 server.log）
cd /d "%~dp0"
set SCRIPT_DIR=%~dp0
set PY_PATH=C:\Users\admin\AppData\Roaming\TRAE SOLO CN\ModularData\ai-agent\vm\tools\python\python.exe
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%PY_PATH%' -ArgumentList 'server.py' -WorkingDirectory '%SCRIPT_DIR%' -WindowStyle Hidden -RedirectStandardOutput '%SCRIPT_DIR%server.log' -RedirectStandardError '%SCRIPT_DIR%server_err.log'"
exit
