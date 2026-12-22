@echo off
setlocal
cd /d "%~dp0"
set "UV_CACHE_DIR=%CD%\.uv-cache"
if not exist "%~dp0dist\.relay\tmp\" mkdir "%~dp0dist\.relay\tmp" 2>nul
if exist "%~dp0dist\.relay\tmp\" (
  set "TEMP=%~dp0dist\.relay\tmp"
  set "TMP=%~dp0dist\.relay\tmp"
)
set "RELAY_EXE=Relay-0.12.exe"
set "RELAY_PATH=%~dp0dist\%RELAY_EXE%"
if exist "%RELAY_PATH%" goto :launch
set "RELAY_PATH=%~dp0%RELAY_EXE%"
if exist "%RELAY_PATH%" goto :launch
if exist "%~dp0dist\Relay*.exe" goto :missing
if exist "%~dp0Relay*.exe" goto :missing
if not exist "%~dp0pyproject.toml" goto :missing
uv.exe run --locked python -m relay %*
if errorlevel 1 pause
exit /b %errorlevel%

:launch
if /i "%~1"=="self-test" goto :check
start "" "%RELAY_PATH%" %*
exit /b %errorlevel%

:check
start "" /wait "%RELAY_PATH%" self-test
exit /b %errorlevel%

:missing
echo Missing %RELAY_EXE%. Extract the complete release or run build-exe.cmd from source.
if "%~1"=="" pause
exit /b 1
