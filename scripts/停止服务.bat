@echo off
chcp 65001 >nul
echo 正在停止 8765 端口上的求职投递助手服务...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('已停止 PID ' + $_.OwningProcess) }"
echo 完成，按任意键关闭
pause >nul
