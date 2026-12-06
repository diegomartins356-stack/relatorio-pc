@echo off
chcp 65001 >nul
rem Cria um atalho na pasta Inicializar do Windows apontando dinamicamente
rem para o pythonw.exe encontrado no sistema e o relatorio_pc.py desta pasta.

set "PASTA=%~dp0"
if "%PASTA:~-1%"=="\" set "PASTA=%PASTA:~0,-1%"
set "ATALHO=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Relatorio PC.lnk"
set "SCRIPT=%PASTA%\relatorio_pc.py"

for /f "delims=" %%i in ('where pythonw 2^>nul') do (
    set "PYW=%%i"
    goto :encontrou
)

echo [ERRO] Nao encontrei o pythonw.exe no PATH do Windows.
echo Verifique se o Python esta instalado corretamente e tente novamente.
pause
exit /b 1

:encontrou
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = New-Object -ComObject WScript.Shell; $a = $s.CreateShortcut($env:ATALHO); $a.TargetPath = $env:PYW; $a.Arguments = [char]34 + $env:SCRIPT + [char]34; $a.WorkingDirectory = $env:PASTA; $a.Description = 'Relatorio do PC'; $a.Save(); Write-Host 'Pronto! Atalho criado:' $a.FullName"

echo.
echo Agora reinicie o PC (ou execute o atalho manualmente uma vez).
echo O script vai iniciar sozinho em segundo plano, sem abrir janela.
echo.
echo Para conferir se esta rodando: Gerenciador de Tarefas
echo (Ctrl+Shift+Esc) ^> Detalhes ^> procure por pythonw.exe.
pause
