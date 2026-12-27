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
# 2. Check CUDA / GPU
# ------------------------------------------------------------------
Write-Step "Checking GPU/CUDA support..."
$nvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvidiaSmi) {
    $gpuInfo = & nvidia-smi --query-gpu=name --format=csv,noheader 2>&1 | Select-Object -First 1
    Write-Ok "NVIDIA GPU detected: $gpuInfo"
    Write-Ok "CUDA acceleration will be used for the Whisper large model."
} else {
    Write-Warn "NVIDIA GPU not detected - CPU-only mode."
    Write-Warn "large-v3 is too slow for live use on a CPU. Set whisper_model to small in config.json."
}

# ------------------------------------------------------------------
# 3. Create project directories FIRST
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
# 4. Install Python dependencies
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
# 5. VB-Audio Virtual Cable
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
# 6. Download the speech model
# ------------------------------------------------------------------
Write-Step "Downloading the large-v3 speech model (about 3 GB, once)..."
$downloadModel = Read-Host "  Download now? Otherwise it downloads at first start. (Y/n)"
if ($downloadModel -ne 'n' -and $downloadModel -ne 'N') {
    & python -c "from faster_whisper import download_model; download_model('large-v3')"
    if ($LASTEXITCODE -eq 0) {
        Write-Ok "Model downloaded."
    } else {
        Write-Warn "Download failed. Meetly AI will try again at first start."
    }
}

# ------------------------------------------------------------------
# 7. Desktop shortcut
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
# 8. Optional auto-start via Task Scheduler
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
