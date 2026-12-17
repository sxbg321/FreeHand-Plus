@echo off
setlocal
cd /d "%~dp0.."
uv run --locked --isolated --no-editable --reinstall-package freehand-ai ^
  --python 3.12 --extra windows python -I scripts/build_webview2.py %*
exit /b %errorlevel%
