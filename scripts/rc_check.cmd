@echo off
setlocal DisableDelayedExpansion
if defined ANTENNA_PY if not exist "%ANTENNA_PY%" set "ANTENNA_PY="
if not defined ANTENNA_PY if exist "%LOCALAPPDATA%\CodexAntenna\py\Scripts\python.exe" set "ANTENNA_PY=%LOCALAPPDATA%\CodexAntenna\py\Scripts\python.exe"
set "PYFLAGS="
if not defined ANTENNA_PY (
  where py.exe >nul 2>&1
  if errorlevel 1 (
    set "ANTENNA_PY=python.exe"
  ) else (
    set "ANTENNA_PY=py.exe"
    set "PYFLAGS=-3"
  )
)
if "%~1"=="" (
  "%ANTENNA_PY%" %PYFLAGS% -B -X utf8 "%~dp0rc_check.py" --show
) else (
  "%ANTENNA_PY%" %PYFLAGS% -B -X utf8 "%~dp0rc_check.py" --show --archive "%~f1"
)
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
exit /b %RC%
