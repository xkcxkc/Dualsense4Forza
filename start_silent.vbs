Option Explicit
Dim shell, folder, q
Set shell = CreateObject("WScript.Shell")
folder = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
q = Chr(34)
shell.Run q & folder & "\.venv\Scripts\pythonw.exe" & q & " " & q & folder & "\main.py" & q & " --minimized", 0, False
