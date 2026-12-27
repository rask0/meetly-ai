@echo off
echo ============================================
echo  Meetly AI - Installation Check
echo ============================================
echo.
echo Checking files in: %~dp0
echo.

SET MISSING=0

echo [main files]
IF EXIST "%~dp0main.py"         (echo   [OK] main.py)          ELSE (echo   [MISSING] main.py        & SET MISSING=1)
IF EXIST "%~dp0config.json"     (echo   [OK] config.json)       ELSE (echo   [MISSING] config.json    & SET MISSING=1)
IF EXIST "%~dp0requirements.txt"(echo   [OK] requirements.txt)  ELSE (echo   [MISSING] requirements.txt & SET MISSING=1)

echo.
echo [meetly package folder]
IF EXIST "%~dp0meetly\__init__.py"           (echo   [OK] meetly\__init__.py)           ELSE (echo   [MISSING] meetly\__init__.py            & SET MISSING=1)
IF EXIST "%~dp0meetly\config.py"             (echo   [OK] meetly\config.py)             ELSE (echo   [MISSING] meetly\config.py              & SET MISSING=1)
IF EXIST "%~dp0meetly\audio_capture.py"      (echo   [OK] meetly\audio_capture.py)      ELSE (echo   [MISSING] meetly\audio_capture.py       & SET MISSING=1)
IF EXIST "%~dp0meetly\transcription_engine.py" (echo   [OK] meetly\transcription_engine.py) ELSE (echo   [MISSING] meetly\transcription_engine.py & SET MISSING=1)
IF EXIST "%~dp0meetly\teams_monitor.py"      (echo   [OK] meetly\teams_monitor.py)      ELSE (echo   [MISSING] meetly\teams_monitor.py       & SET MISSING=1)
IF EXIST "%~dp0meetly\note_manager.py"       (echo   [OK] meetly\note_manager.py)       ELSE (echo   [MISSING] meetly\note_manager.py        & SET MISSING=1)
IF EXIST "%~dp0meetly\tray_app.py"           (echo   [OK] meetly\tray_app.py)           ELSE (echo   [MISSING] meetly\tray_app.py            & SET MISSING=1)
IF EXIST "%~dp0meetly\autostart.py"          (echo   [OK] meetly\autostart.py)          ELSE (echo   [MISSING] meetly\autostart.py           & SET MISSING=1)
IF EXIST "%~dp0meetly\logger.py"             (echo   [OK] meetly\logger.py)             ELSE (echo   [MISSING] meetly\logger.py              & SET MISSING=1)

echo.
echo [models folder]
IF EXIST "%~dp0models\download-ggml-model.cmd" (echo   [OK] models\download-ggml-model.cmd) ELSE (echo   [MISSING] models\download-ggml-model.cmd & SET MISSING=1)
IF EXIST "%~dp0models\ggml-large.bin"       (echo   [OK] models\ggml-large.bin)        ELSE (echo   [WARNING] models\ggml-large.bin not yet downloaded)

echo.
IF "%MISSING%"=="1" (
    echo ============================================
    echo  MISSING FILES DETECTED
    echo  The meetly\ subfolder was not copied.
    echo  See instructions below.
    echo ============================================
    echo.
    echo Your folder structure must look like this:
    echo   meetly-ai\
    echo     main.py
    echo     start.bat
    echo     config.json
    echo     requirements.txt
    echo     meetly\               ^<^<^< this subfolder is required
    echo       __init__.py
    echo       config.py
    echo       audio_capture.py
    echo       transcription_engine.py
    echo       teams_monitor.py
    echo       note_manager.py
    echo       tray_app.py
    echo       autostart.py
    echo       logger.py
    echo     models\
    echo       download-ggml-model.cmd
) ELSE (
    echo  All files present. Run start.bat to launch Meetly AI.
)
echo.
pause
