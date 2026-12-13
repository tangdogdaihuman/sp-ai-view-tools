@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $dest=Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Adobe\Adobe Substance 3D Painter\python\plugins'; python .\install.py --plugins $dest; exit $LASTEXITCODE"
if errorlevel 1 (echo Installation failed. See above.) else (echo Enable sp_ai_view_tools in Painter's Python menu.)
pause
