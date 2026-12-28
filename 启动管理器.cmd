@echo off
setlocal
set "PY=%AI_TOOLS_PYTHON%"
if not "%PY%"=="" if exist "%PY%" goto :launch

where pyw >nul 2>nul
if %errorlevel%==0 (
  start "AI Tools Manager" /D "%~dp0Manager" pyw -3.12 -B -X utf8 "%~dp0Manager\app.pyw"
  exit /b 0
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "AI Tools Manager" /D "%~dp0Manager" pythonw -B -X utf8 "%~dp0Manager\app.pyw"
  exit /b 0
)

echo Python 3.12+ (pythonw / pyw) not found in PATH.
echo Please install Python 3.12+ or set AI_TOOLS_PYTHON to your pythonw.exe path.
pause
exit /b 1

:launch
start "AI Tools Manager" /D "%~dp0Manager" "%PY%" -B -X utf8 "%~dp0Manager\app.pyw"
