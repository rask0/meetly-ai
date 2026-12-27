@echo off
REM Meetly AI Launcher

REM Get the absolute directory this .bat file lives in
SET "MEETLY_DIR=%~dp0"
REM Remove trailing backslash
IF "%MEETLY_DIR:~-1%"=="\" SET "MEETLY_DIR=%MEETLY_DIR:~0,-1%"

echo [Meetly AI] Project dir: %MEETLY_DIR%

REM Change to project directory
cd /d "%MEETLY_DIR%"
echo [Meetly AI] Working dir: %CD%

REM Launch Python with the project dir explicitly on PYTHONPATH
SET "PYTHONPATH=%MEETLY_DIR%;%PYTHONPATH%"
REM Use the app's own Python environment when there is one
SET "MEETLY_PYTHON=python"
IF EXIST "%MEETLY_DIR%\.venv\Scripts\python.exe" SET "MEETLY_PYTHON=%MEETLY_DIR%\.venv\Scripts\python.exe"
"%MEETLY_PYTHON%" "%MEETLY_DIR%\main.py" %*

IF %ERRORLEVEL% NEQ 0 (
    echo.
    echo Meetly AI exited with error code %ERRORLEVEL%
    pause
)
