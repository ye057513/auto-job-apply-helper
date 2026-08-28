' 求职投递助手 · 本地服务（完全无窗口后台启动）
' 双击本文件后无任何窗口弹出，服务在后台运行，日志写 server.log
Set ws = CreateObject("WScript.Shell")
ws.CurrentDirectory = "C:\Users\admin\AppData\Roaming\Tencent\Marvis\User\oAN1i2ceoM0vu22J0_ZM3Lb2YmCU\skills\custom\job-application-assistant\scripts"
ws.Run "cmd /c 启动服务.bat", 0, False
