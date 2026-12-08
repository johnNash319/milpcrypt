@echo off
cd /d "%~dp0"

rem Prefer the project virtual environment when it exists; otherwise fall
rem back to whichever "python" is first on PATH.
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

"%PY%" -c "import milpcrypt, streamlit, plotly" >nul 2>&1
if errorlevel 1 (
    echo Installing milpcrypt and the UI dependencies. This may take a minute...
    "%PY%" -m pip install -e ".[dev,milp,ui]"
    if errorlevel 1 goto error
)

"%PY%" -m milpcrypt ui
if errorlevel 1 goto error
exit /b 0

:error
echo.
echo The UI could not start.
echo Install the full feature set and try again:
echo   python -m pip install -e ".[dev,milp,ui]"
echo.
echo If pip refuses because this Python is externally managed, create a
echo virtual environment first and run this launcher again:
echo   python -m venv .venv
echo.
pause
exit /b 1
