@echo off
setlocal

rem Ensure script runs from this directory
cd /d "%~dp0"

set "CONDA_BASE_PYTHON=C:\ProgramData\anaconda3\python.exe"

if exist "%CONDA_BASE_PYTHON%" (
    "%CONDA_BASE_PYTHON%" focus_cam.py %*
) else (
    python focus_cam.py %*
)

endlocal
