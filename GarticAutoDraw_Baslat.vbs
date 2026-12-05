Option Explicit

Dim shell, files, folder, python, quote
Set shell = CreateObject("WScript.Shell")
Set files = CreateObject("Scripting.FileSystemObject")
folder = files.GetParentFolderName(WScript.ScriptFullName)
python = files.BuildPath(folder, ".venv\Scripts\pythonw.exe")
quote = Chr(34)
shell.CurrentDirectory = folder

If files.FileExists(python) Then
    shell.Run quote & python & quote & " main.py", 1, False
Else
    shell.Run "pythonw.exe main.py", 1, False
End If
