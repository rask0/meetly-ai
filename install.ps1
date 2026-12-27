# ============================================================
#  Meetly AI - Windows 11 Installation Script
#  Configured for Albanian (Shqip) meetings
#
#  HOW TO RUN (from the meetly-ai folder):
#    Right-click install.ps1 -> "Run with PowerShell"
#  OR from a terminal in the meetly-ai folder:
#    PowerShell -ExecutionPolicy Bypass -File .\install.ps1
# ============================================================

$ErrorActionPreference = "Stop"
$AppName = "Meetly AI"

# ------------------------------------------------------------------
# Robust script directory detection.
# $MyInvocation.MyCommand.Path is empty when the script is launched
# via "Run with PowerShell" from Explorer, or dot-sourced.
# We fall through multiple methods until we have a usable path.
# ------------------------------------------------------------------
function Get-ScriptDir {
    # Method 1: $PSScriptRoot - set by PowerShell 3+ for -File invocations
    if ($PSScriptRoot -and (Test-Path $PSScriptRoot)) {
        return $PSScriptRoot
    }
    # Method 2: MyInvocation path
    if ($MyInvocation.MyCommand.Path) {
        $d = Split-Path -Parent $MyInvocation.MyCommand.Path
        if ($d -and (Test-Path $d)) { return $d }
    }
    # Method 3: Current working directory (user cd'd to the folder first)
    $cwd = (Get-Location).Path
    if (Test-Path (Join-Path $cwd "requirements.txt")) {
        return $cwd
    }
    # Method 4: Ask the user
    Write-Host ""
    Write-Host "  Could not auto-detect the Meetly AI folder." -ForegroundColor Yellow
    $userPath = Read-Host "  Enter full path to the meetly-ai folder (e.g. C:\Users\You\meetly-ai)"
    if ($userPath -and (Test-Path $userPath)) { return $userPath }
    throw "Cannot determine install directory. cd into the meetly-ai folder and re-run."
}

$ScriptDir = Get-ScriptDir
Write-Host "  Install directory: $ScriptDir" -ForegroundColor DarkGray

# Immediately cd into the project directory so all relative paths work
Set-Location $ScriptDir

function Write-Step($msg) { Write-Host "`n[*] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "    [!]  $msg" -ForegroundColor Yellow }
function Write-Fail($msg) { Write-Host "    [FAIL] $msg" -ForegroundColor Red }

Write-Host "`n============================================" -ForegroundColor Magenta
Write-Host "  $AppName Installer" -ForegroundColor Magenta
Write-Host "  Configured for Albanian (Shqip) meetings" -ForegroundColor Magenta
Write-Host "============================================`n" -ForegroundColor Magenta

# ------------------------------------------------------------------
# 1. Check Python 3.9+
# ------------------------------------------------------------------
Write-Step "Checking Python version..."
try {
    $pyver = & python --version 2>&1
    if ($pyver -match "Python (\d+)\.(\d+)") {
        $major = [int]$Matches[1]; $minor = [int]$Matches[2]
        if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 9)) {
            throw "Python 3.9+ required, found $pyver"
        }
        Write-Ok "$pyver"
    } else { throw "Could not parse Python version from: $pyver" }
} catch {
    Write-Fail $_
    Write-Host "  Install Python 3.11+ from https://python.org/downloads" -ForegroundColor Yellow
    Write-Host "  Check 'Add Python to PATH' during installation." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"; exit 1
}

# ------------------------------------------------------------------
# 2. Check FFmpeg
# ------------------------------------------------------------------
Write-Step "Checking FFmpeg..."
$ffmpegPath = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ffmpegPath) {
    Write-Ok "Found: $($ffmpegPath.Source)"
} else {
    Write-Warn "FFmpeg not found in PATH."
    $installFF = Read-Host "    Install FFmpeg via winget? (Y/n)"
    if ($installFF -ne 'n' -and $installFF -ne 'N') {
        try {
            winget install --id Gyan.FFmpeg --source winget --silent --accept-package-agreements --accept-source-agreements
            Write-Ok "FFmpeg installed. Restart your terminal if PATH is not updated."
        } catch {
            Write-Warn "winget install failed. Download manually: https://ffmpeg.org/download.html"
            Write-Warn "Extract to C:\ffmpeg and add C:\ffmpeg\bin to your PATH."
        }
    } else {
        Write-Warn "Skipping FFmpeg. sounddevice fallback will still work for audio capture."
    }
}

# ------------------------------------------------------------------
# 3. Check CUDA / GPU
# ------------------------------------------------------------------
Write-Step "Checking GPU/CUDA support..."
$nvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvidiaSmi) {
    $gpuInfo = & nvidia-smi --query-gpu=name --format=csv,noheader 2>&1 | Select-Object -First 1
    Write-Ok "NVIDIA GPU detected: $gpuInfo"
    Write-Ok "CUDA acceleration will be used for the Whisper large model."
} else {
    Write-Warn "NVIDIA GPU not detected - CPU-only mode."
    Write-Warn "Large model on CPU: ~30s per 5s chunk. GPU strongly recommended."
    Write-Warn "AMD users: install onnxruntime-directml for DirectML acceleration."
}

# ------------------------------------------------------------------
# 4. Create project directories FIRST
#    (before pip runs, and before the model download)
# ------------------------------------------------------------------
Write-Step "Creating project directories..."
$dirsToCreate = @("models", "output", "logs")
foreach ($dirName in $dirsToCreate) {
    $dirPath = Join-Path $ScriptDir $dirName
    if (-not (Test-Path $dirPath)) {
        try {
            New-Item -ItemType Directory -Path $dirPath -Force | Out-Null
            Write-Ok "Created: $dirPath"
        } catch {
            Write-Fail "Cannot create: $dirPath"
            Write-Fail "Error: $_"
            Write-Host ""
            Write-Host "  The script may be running from a protected system folder." -ForegroundColor Yellow
            Write-Host "  Move meetly-ai to your home directory and retry, e.g.:" -ForegroundColor Yellow
            Write-Host "    C:\Users\$env:USERNAME\meetly-ai" -ForegroundColor Cyan
            Read-Host "Press Enter to exit"; exit 1
        }
    } else {
        Write-Ok "Exists:  $dirPath"
    }
}

# ------------------------------------------------------------------
# 5. Install Python dependencies
# ------------------------------------------------------------------
Write-Step "Installing Python dependencies..."
$reqFile = Join-Path $ScriptDir "requirements.txt"
if (-not (Test-Path $reqFile)) {
    Write-Fail "requirements.txt not found at: $reqFile"
    Write-Fail "Ensure you are running this script from inside the meetly-ai folder."
    Read-Host "Press Enter to exit"; exit 1
}
try {
    Write-Host "  Upgrading pip..." -ForegroundColor DarkGray
    & python -m pip install --upgrade pip --quiet
    Write-Host "  Installing packages..." -ForegroundColor DarkGray
    & python -m pip install -r $reqFile
    Write-Ok "Python dependencies installed."
} catch {
    Write-Fail "pip install failed: $_"
    Read-Host "Press Enter to exit"; exit 1
}

# ------------------------------------------------------------------
# 6. VB-Audio Virtual Cable
# ------------------------------------------------------------------
Write-Step "VB-Audio Virtual Cable setup..."
Write-Host ""
Write-Host "  VB-Audio Virtual Cable routes Teams audio into Meetly AI." -ForegroundColor White
Write-Host "  FREE for personal use: https://vb-audio.com/Cable/" -ForegroundColor White
Write-Host ""
$installCable = Read-Host "  Open VB-Audio download page? (Y/n)"
if ($installCable -ne 'n' -and $installCable -ne 'N') {
    Start-Process "https://vb-audio.com/Cable/"
    Write-Host ""
    Write-Host "  After downloading:" -ForegroundColor Yellow
    Write-Host "  1. Extract the zip" -ForegroundColor Yellow
    Write-Host "  2. Right-click VBCABLE_Setup_x64.exe -> Run as Administrator" -ForegroundColor Yellow
    Write-Host "  3. Click Install Driver" -ForegroundColor Yellow
    Write-Host "  4. Reboot when prompted" -ForegroundColor Yellow
    Read-Host "`n  Press Enter after installing VB-Audio Cable (or Enter to skip)"
}

Write-Host ""
Write-Host "  IMPORTANT: Configure Teams audio" -ForegroundColor Magenta
Write-Host "  ==================================" -ForegroundColor Magenta
Write-Host "  Teams -> Settings -> Devices:" -ForegroundColor White
Write-Host "    Speaker:    CABLE Input (VB-Audio Virtual Cable)" -ForegroundColor Cyan
Write-Host "    Microphone: your real microphone (unchanged)" -ForegroundColor Cyan
Write-Host "  Use headphones during meetings (or VoiceMeeter for split routing)." -ForegroundColor Yellow
Write-Host ""

# ------------------------------------------------------------------
# 7. Download Whisper large model
# ------------------------------------------------------------------
Write-Step "Downloading Whisper GGML large model (required for Albanian/Shqip)..."

$modelsDir   = Join-Path $ScriptDir "models"
$modelScript = Join-Path $modelsDir "download-ggml-model.cmd"
$modelFile   = Join-Path $modelsDir "ggml-large.bin"
$modelUrl    = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large.bin"

if (Test-Path $modelFile) {
    $sizeMB = [math]::Round((Get-Item $modelFile).Length / 1MB, 0)
    Write-Ok "Model already downloaded: $modelFile ($sizeMB MB)"
} else {
    Write-Host ""
    Write-Host "  Albanian requires the LARGE model for good accuracy." -ForegroundColor White
    Write-Host "  Medium/small models misrecognise Albanian digraphs" -ForegroundColor Yellow
    Write-Host "  (xh, gj, nj, ll, rr, sh, zh, th, dh) and Gheg/Tosk dialects." -ForegroundColor Yellow
    Write-Host "  GPU with 6+ GB VRAM recommended for real-time speed." -ForegroundColor White
    Write-Host ""
    $downloadModel = Read-Host "  Download large model (~3.1 GB)? (Y/n)"

    if ($downloadModel -ne 'n' -and $downloadModel -ne 'N') {
        Write-Host "  Target: $modelFile" -ForegroundColor DarkGray
        Write-Host "  This may take 5-15 minutes..." -ForegroundColor White

        $downloaded = $false

        # Attempt 1: run the batch helper script
        if (Test-Path $modelScript) {
            Write-Host "  Using download-ggml-model.cmd..." -ForegroundColor DarkGray
            $proc = Start-Process -FilePath "cmd.exe" `
                -ArgumentList "/c `"$modelScript`" large" `
                -WorkingDirectory $modelsDir `
                -Wait -PassThru -NoNewWindow
            if ((Test-Path $modelFile) -and (Get-Item $modelFile).Length -gt 100MB) {
                $downloaded = $true
            } else {
                Write-Warn "Batch script did not produce the file; falling back to PowerShell download."
            }
        }

        # Attempt 2: PowerShell Invoke-WebRequest directly
        if (-not $downloaded) {
            Write-Host "  Downloading via PowerShell (Invoke-WebRequest)..." -ForegroundColor DarkGray
            try {
                [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
                $ProgressPreference = 'Continue'
                Invoke-WebRequest -Uri $modelUrl -OutFile $modelFile -UseBasicParsing
                if ((Test-Path $modelFile) -and (Get-Item $modelFile).Length -gt 100MB) {
                    $downloaded = $true
                }
            } catch {
                Write-Warn "Invoke-WebRequest failed: $_"
            }
        }

        # Attempt 3: curl (ships with Windows 10/11)
        if (-not $downloaded) {
            $curlExe = Get-Command curl.exe -ErrorAction SilentlyContinue
            if ($curlExe) {
                Write-Host "  Downloading via curl..." -ForegroundColor DarkGray
                & curl.exe -L --progress-bar -o $modelFile $modelUrl
                if ((Test-Path $modelFile) -and (Get-Item $modelFile).Length -gt 100MB) {
                    $downloaded = $true
                }
            }
        }

        if ($downloaded) {
            $sizeMB = [math]::Round((Get-Item $modelFile).Length / 1MB, 0)
            Write-Ok "Model downloaded: $modelFile ($sizeMB MB)"
        } else {
            Write-Warn "Automatic download failed. Please download manually:"
            Write-Warn "  URL : $modelUrl"
            Write-Warn "  Save to: $modelFile"
        }
    } else {
        Write-Warn "Skipping model download."
        Write-Warn "Download it later with:  cd models && download-ggml-model.cmd large"
        Write-Warn "NOTE: small/medium models give significantly worse results for Albanian."
    }
}

# ------------------------------------------------------------------
# 8. Desktop shortcut
# ------------------------------------------------------------------
Write-Step "Creating desktop shortcut..."
try {
    $pythonExe    = (Get-Command python -ErrorAction Stop).Source
    $mainPy       = Join-Path $ScriptDir "main.py"
    $shortcutPath = Join-Path ([Environment]::GetFolderPath("Desktop")) "Meetly AI.lnk"
    $wsh          = New-Object -ComObject WScript.Shell
    $shortcut     = $wsh.CreateShortcut($shortcutPath)
    $shortcut.TargetPath      = $pythonExe
    $shortcut.Arguments       = "`"$mainPy`""
    $shortcut.WorkingDirectory = $ScriptDir
    $shortcut.Description     = "Meetly AI - Albanian Meeting Transcription"
    $shortcut.Save()
    Write-Ok "Shortcut: $shortcutPath"
} catch {
    Write-Warn "Could not create shortcut: $_"
}

# ------------------------------------------------------------------
# 9. Optional auto-start via Task Scheduler
# ------------------------------------------------------------------
Write-Step "Auto-start configuration..."
$autoStart = Read-Host "  Register Meetly AI to start automatically with Windows? (Y/n)"
if ($autoStart -ne 'n' -and $autoStart -ne 'N') {
    $pyCode = "import sys; sys.path.insert(0, r'$ScriptDir'); from meetly.autostart import register_task_scheduler; register_task_scheduler(); print('done')"
    try {
        & python -c $pyCode
        Write-Ok "Auto-start registered via Task Scheduler."
    } catch {
        Write-Warn "Auto-start registration failed: $_"
        Write-Warn "Register later from Settings -> Auto-Start inside Meetly AI."
    }
}

# ------------------------------------------------------------------
# Done
# ------------------------------------------------------------------
Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "  Installation Complete!" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host ""
Write-Host "  Start Meetly AI:" -ForegroundColor White
Write-Host "    python main.py" -ForegroundColor Cyan
Write-Host "  Or use the 'Meetly AI' desktop shortcut." -ForegroundColor White
Write-Host ""
Write-Host "  The app lives in the system tray." -ForegroundColor White
Write-Host "  It auto-records when a Teams meeting is detected." -ForegroundColor White
Write-Host "  Language: Albanian (sq) - pre-configured." -ForegroundColor White
Write-Host ""
Read-Host "Press Enter to close"
