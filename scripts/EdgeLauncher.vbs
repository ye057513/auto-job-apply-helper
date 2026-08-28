Option Explicit
Dim fso, shell, scriptDir, output, re, exec
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

' 1. check if port 8765 is already listening
Set exec = shell.Exec("netstat -ano")
output = LCase(exec.StdOut.ReadAll)
Set re = New RegExp
re.Pattern = ":8765\s+.*LISTENING"
re.IgnoreCase = True

If Not re.Test(output) Then
    ' 2. port not listening -> start local service silently in hidden window
    shell.Run "cmd /c call """ & scriptDir & "\Æô¶¯·þÎñ.bat""", 0, False
    WScript.Sleep 2000
End If

' 3. launch Edge normally
shell.Run """C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe""", 1, False