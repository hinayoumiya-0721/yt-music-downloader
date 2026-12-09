Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = baseDir & "\.venv\Scripts\pythonw.exe"
appPy = baseDir & "\app.py"

If Not fso.FileExists(pyw) Then
    MsgBox "Python virtual environment (.venv) was not found in:" & vbCrLf & baseDir, 16, "YT Music Downloader"
    WScript.Quit 1
End If

If Not fso.FileExists(appPy) Then
    MsgBox "app.py was not found in:" & vbCrLf & baseDir, 16, "YT Music Downloader"
    WScript.Quit 1
End If

shell.CurrentDirectory = baseDir
shell.Run """" & pyw & """ """ & appPy & """", 0, False
