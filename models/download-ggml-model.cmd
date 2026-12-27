@echo off
REM ============================================================
REM  Meetly AI - Download Whisper GGML Model
REM  Usage: download-ggml-model.cmd [model_name]
REM  Available: tiny, base, small, medium, large, large-v2, large-v3
REM
REM  DEFAULT: large
REM  Albanian (Shqip) is a low-resource language in Whisper's training
REM  data. The large model gives substantially better accuracy for Albanian
REM  than medium, especially for fast speech, dialects (Gheg/Tosk), and
REM  Albanian-specific digraphs (xh, gj, nj, ll, rr, sh, zh, th, dh).
REM  GPU with >=6 GB VRAM is recommended for the large model.
REM ============================================================

setlocal EnableDelayedExpansion

SET MODEL=%1
IF "%MODEL%"=="" SET MODEL=large

SET MODELS_DIR=%~dp0models
IF NOT EXIST "%MODELS_DIR%" mkdir "%MODELS_DIR%"

SET OUT_FILE=%MODELS_DIR%\ggml-%MODEL%.bin

IF EXIST "%OUT_FILE%" (
    echo [OK] Model already exists: %OUT_FILE%
    goto :done
)

echo Downloading Whisper GGML model: %MODEL%
echo Destination: %OUT_FILE%
echo.

REM Primary: Hugging Face ggerganov/whisper.cpp
SET HF_URL=https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-%MODEL%.bin

REM Try curl (Windows 11 built-in)
where curl >nul 2>&1
IF %ERRORLEVEL% EQU 0 (
    echo Using curl...
    curl -L --progress-bar -o "%OUT_FILE%" "%HF_URL%"
    IF %ERRORLEVEL% EQU 0 goto :verify
    echo curl failed, trying PowerShell...
)

REM Fallback: PowerShell Invoke-WebRequest
powershell -Command "& { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri '%HF_URL%' -OutFile '%OUT_FILE%' -UseBasicParsing }"
IF %ERRORLEVEL% NEQ 0 (
    echo.
    echo ERROR: Download failed. Please manually download:
    echo   %HF_URL%
    echo and place it at: %OUT_FILE%
    exit /b 1
)

:verify
IF NOT EXIST "%OUT_FILE%" (
    echo ERROR: File not created.
    exit /b 1
)

FOR %%F IN ("%OUT_FILE%") DO (
    SET SIZE=%%~zF
    IF !SIZE! LSS 10000 (
        echo ERROR: Downloaded file is too small ^(!SIZE! bytes^). Download may have failed.
        del "%OUT_FILE%"
        exit /b 1
    )
)

echo.
echo [OK] Model downloaded successfully: %OUT_FILE%

:done
echo.
echo Model sizes for reference (Albanian accuracy improves significantly with larger models):
echo   tiny    ~75 MB   - Not recommended for Albanian
echo   base    ~142 MB  - Not recommended for Albanian
echo   small   ~466 MB  - Acceptable for clear speech only
echo   medium  ~1.5 GB  - Usable but misses Albanian-specific sounds
echo   large   ~3.1 GB  ^<-- DEFAULT, recommended for Albanian (Shqip)
echo   large-v3 ~3.1 GB - Newest, best overall accuracy
echo.
endlocal
