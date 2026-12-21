@echo off
setlocal
cd /d "%~dp0"
set "UV_CACHE_DIR=%CD%\.uv-cache"
set "PYINSTALLER_CONFIG_DIR=%CD%\build\pyinstaller-cache"
uv.exe sync --locked --group build --no-python-downloads --inexact
if errorlevel 1 goto :fail
".venv\Scripts\pyinstaller.exe" --noconfirm --clean relay.spec
if errorlevel 1 goto :fail
echo.
echo Built dist\Relay-0.11.exe
exit /b 0

:fail
echo 打包失败，请查看上面的输出。
pause
exit /b 1
