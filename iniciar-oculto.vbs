' Inicia o Relatorio do PC em segundo plano sem abrir janela de console.
' Detecta automaticamente a pasta onde este arquivo esta salvo.

Dim WshShell, fso, pastaAtual, script
Set fso = CreateObject("Scripting.FileSystemObject")
pastaAtual = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(pastaAtual, "relatorio_pc.py")

Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = pastaAtual
WshShell.Run "pythonw.exe """ & script & """", 0, False
