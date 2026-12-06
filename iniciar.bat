@echo off
chcp 65001 >nul
cd /d %~dp0
python relatorio_pc.py
echo.
echo O script parou. Pressione qualquer tecla para fechar.
pause >nul
