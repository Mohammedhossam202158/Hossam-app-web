' Opens the program with no cmd window. Only the very first time (before setup) it shows the setup window.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
If fso.FileExists(dir & "\.venv\ready.txt") And fso.FileExists(dir & "\.venv\Scripts\pythonw.exe") Then
    sh.Run """" & dir & "\.venv\Scripts\pythonw.exe"" """ & dir & "\main.py""", 0, False
Else
    sh.Run """" & dir & "\run.bat""", 1, False
End If
