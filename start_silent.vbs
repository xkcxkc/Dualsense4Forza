Option Explicit
Dim shell, fso, folder, q, gameCmd, i, arg, gameDir
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
q = Chr(34)

' Silently launch the tray companion (single-instance mutex handles duplicates)
On Error Resume Next
shell.Run q & folder & "\.venv\Scripts\pythonw.exe" & q & " " & q & folder & "\main.py" & q & " --minimized", 0, False
On Error GoTo 0

' Optional Steam %command% passthrough if invoked via: "C:\Windows\System32\wscript.exe" "...\start_silent.vbs" %command%
If WScript.Arguments.Count > 0 Then
    gameDir = fso.GetParentFolderName(WScript.Arguments(0))
    If Len(gameDir) > 0 And fso.FolderExists(gameDir) Then
        shell.CurrentDirectory = gameDir
    End If
    gameCmd = ""
    For i = 0 To WScript.Arguments.Count - 1
        arg = WScript.Arguments(i)
        If i > 0 Then gameCmd = gameCmd & " "
        If i = 0 Then
            If Left(arg, 1) = q And Right(arg, 1) = q Then
                gameCmd = gameCmd & arg
            Else
                gameCmd = gameCmd & q & arg & q
            End If
        ElseIf InStr(arg, " ") > 0 And Left(arg, 1) <> q Then
            gameCmd = gameCmd & q & arg & q
        Else
            gameCmd = gameCmd & arg
        End If
    Next
    shell.Run gameCmd, 1, True
End If
