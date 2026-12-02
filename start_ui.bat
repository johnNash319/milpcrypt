@echo off
cd /d "%~dp0"

python -c "import milpcrypt, streamlit, plotly" >nul 2>&1
if errorlevel 1 (
    echo Installing milpcrypt and the UI dependencies. This may take a minute...
    python -m pip install -e ".[dev,milp,ui]"
    if errorlevel 1 goto error
)

python -m milpcrypt ui
if errorlevel 1 goto error
exit /b 0

:error
echo.
echo The UI could not start.
echo Install the full feature set and try again:
echo   python -m pip install -e ".[dev,milp,ui]"
echo.
pause
exit /b 1
