# Meetly AI 🎙️

**Offline Albanian (Shqip) meeting transcription for Microsoft Teams on Windows.**

Meetly AI captures Teams meeting audio in real-time, transcribes it locally using
[OpenAI Whisper](https://github.com/openai/whisper), and exports timestamped transcripts,
subtitles, and notes — automatically, every meeting. No cloud, no API keys, fully private.

---

## How It Works

```
Teams audio
    → VB-Audio Virtual Cable (audio routing)
    → Meetly AI audio capture (native sample rate → resampled to 16 kHz)
    → OpenAI Whisper large-v3 (local inference, GPU or CPU)
    → Transcript segments (Albanian language pinned: sq)
    → Export: .txt / .srt / .json / .md
```

---

## Requirements

| Component | Minimum | Recommended |
|---|---|---|
| OS | Windows 10 | Windows 11 |
| Python | 3.9+ | 3.11+ |
| RAM | 8 GB | 16 GB+ |
| GPU | — | NVIDIA RTX (6 GB+ VRAM) |
| Disk | 4 GB free | 6 GB free |

**Required software:**
- [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) — free, routes Teams audio to Meetly
- Microsoft Teams (new `ms-teams.exe` or classic `Teams.exe`)

---

## Installation

### 1. Place files

Copy the `meetly-ai` folder to your home directory — **not** inside `C:\Windows\System32`
or any other protected location:

```
C:\Users\YourName\meetly-ai\    ← correct
C:\Windows\System32\meetly-ai\  ← will fail (permission errors)
```

The folder must contain:
```
meetly-ai\
  main.py
  start.bat
  config.json
  requirements.txt
  install.ps1
  meetly\
    __init__.py
    config.py
    logger.py
    audio_capture.py
    transcription_engine.py
    teams_monitor.py
    note_manager.py
    tray_app.py
    autostart.py
  models\
    download-ggml-model.cmd
```

### 2. Install Python dependencies

```powershell
pip install -r requirements.txt
```

### 3. Install PyTorch

**NVIDIA GPU (recommended):**
```powershell
pip install torch --index-url https://download.pytorch.org/whl/cu121
```

**CPU only:**
```powershell
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

Verify your GPU is detected:
```powershell
python -c "import torch; print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0))"
```

### 4. Install VB-Audio Virtual Cable

1. Download from [https://vb-audio.com/Cable/](https://vb-audio.com/Cable/)
2. Right-click `VBCABLE_Setup_x64.exe` → **Run as Administrator**
3. Click **Install Driver** and reboot when prompted

### 5. Configure Teams audio routing

In Microsoft Teams → **Settings** → **Devices**:

| Setting | Value |
|---|---|
| **Speaker** | `CABLE Input (VB-Audio Virtual Cable)` |
| **Microphone** | your real microphone (unchanged) |

> ⚠️ Teams audio will go through the virtual cable and won't play through physical speakers.
> Use headphones, or see [VoiceMeeter split routing](#voicemeeter-split-routing) below.

### 6. Start Meetly AI

```powershell
cd C:\Users\YourName\meetly-ai
start.bat
```

Or double-click `start.bat`. The 🎙️ icon appears in the system tray.

On first start, Whisper `large-v3` (~3 GB) downloads automatically to:
```
C:\Users\YourName\.cache\whisper\large-v3.pt
```

---

## Usage

### Automatic recording
Meetly AI polls for Teams meetings using audio activity on the virtual cable. When sustained
audio is detected for 8+ seconds, recording starts automatically.

### Manual recording
Right-click the tray icon → **Start Recording** to begin immediately without waiting for
auto-detection. Use this when already in a meeting when Meetly starts.

### Stopping
Recording stops automatically when the audio goes silent for 15+ seconds, or right-click
tray → **Stop Recording**.

### Finding your transcripts
After each meeting, files are saved to:
```
meetly-ai\output\YYYYMMDD_HHMMSS_Meeting_Topic\
    transcript.txt    ← plain text with timestamps
    transcript.srt    ← subtitle file
    transcript.json   ← structured data
    summary.md        ← markdown summary
```

> **Note:** Transcription continues processing after the meeting ends — the files are written
> only after all audio chunks have been transcribed. The tray icon shows
> **"Finishing transcription..."** while this is happening. Do not close the app until
> it returns to **"Idle"**.

---

## Configuration

Edit `config.json` in the project root. Key settings:

```json
{
  "whisper_model": "large-v3",
  "whisper_model_path": "",
  "use_gpu": true,
  "whisper_language": "sq",
  "audio_device": "CABLE Output (VB-Audio Virtual Cable)",
  "audio_chunk_seconds": 8.0,
  "audio_overlap_seconds": 1.0,
  "silence_threshold": 0.008,
  "teams_poll_interval": 3.0,
  "export_txt": true,
  "export_srt": true,
  "export_json": true
}
```

| Key | Description |
|---|---|
| `whisper_model` | Model name: `large-v3` (best), `large`, `medium`, `small` |
| `whisper_model_path` | Leave empty — openai-whisper manages its own cache |
| `use_gpu` | `true` to use CUDA GPU, `false` for CPU only |
| `whisper_language` | Always `"sq"` for Albanian. Do not change to `"auto"` |
| `audio_device` | Must match the VB-Audio Cable output device name exactly |
| `audio_chunk_seconds` | Length of each transcription chunk (8s recommended) |
| `silence_threshold` | RMS below this value is treated as silence and skipped |
| `teams_poll_interval` | How often (seconds) to check for Teams meetings |

---

## Hardware Guide

### NVIDIA RTX (recommended)

Any RTX card with 6+ GB VRAM runs `large-v3` in real-time:

```json
{ "whisper_model": "large-v3", "use_gpu": true }
```

| Card | VRAM | Load time | Per-chunk |
|---|---|---|---|
| RTX 4060 Laptop | 8 GB | ~16s | ~2-3s |
| RTX 3060 | 12 GB | ~15s | ~2-3s |
| RTX 4090 | 24 GB | ~10s | ~1s |

Install CUDA PyTorch: `pip install torch --index-url https://download.pytorch.org/whl/cu121`

### CPU only (no GPU or old GPU)

The NVIDIA GT 710 and similar old/small GPUs are **not supported** — they have too little
VRAM and PyTorch dropped support for Kepler-era GPUs. Use CPU mode instead:

```json
{ "whisper_model": "small", "use_gpu": false, "whisper_threads": 4 }
```

Recommended models by CPU:

| CPU | Model | Per-chunk |
|---|---|---|
| i7 13th gen (8+ cores) | `medium` | ~15s |
| i5 7th-10th gen (4 cores) | `small` | ~10s |
| Anything slower | `base` | ~5s |

Download the small model for openai-whisper:
```powershell
python -c "import whisper; whisper.load_model('small')"
```

---

## Whisper Model Comparison for Albanian

| Model | Size | Albanian accuracy | Notes |
|---|---|---|---|
| `tiny` | 390 MB | Poor | Many substitution errors on digraphs |
| `base` | 500 MB | Low | Usable for notes, not transcription |
| `small` | 1 GB | Acceptable | Good for CPU-only machines |
| `medium` | 2.5 GB | Good | Fine for most meetings |
| `large` | 2.9 GB | Very good | Solid baseline |
| `large-v3` | 2.9 GB | **Best** | **Recommended** — best multilingual coverage |
| `large-v3-turbo` | 1.6 GB | Very good | ~2× faster, ~5% less accurate than v3 |

### Why language must be pinned to `sq`

Whisper's auto-detector frequently misidentifies Albanian as Serbian (`sr`), Macedonian (`mk`),
or Greek (`el`) due to phonetic surface similarity. This activates the wrong decoding vocabulary
and produces garbled output. Setting `"whisper_language": "sq"` forces the correct decoder
every time.

### Gheg vs Tosk dialects

Whisper does not distinguish Gheg (northern) from Tosk (southern) Albanian. Both are
transcribed using standard Albanian orthography. Accuracy may be slightly lower for
strong regional accents.

---

## Troubleshooting

### App crashes on startup with `ModuleNotFoundError: No module named 'meetly'`

The `meetly\` subfolder is missing. Your folder must contain:
```
meetly-ai\
  meetly\
    __init__.py    ← required
    config.py
    ...
```
Also ensure you are running `start.bat` from inside the `meetly-ai` folder,
not from `C:\Windows\System32` or another location.

### No transcript produced / `Chunks received: 0`

The audio stream opens but receives no data. This is almost always a sample rate mismatch —
the VB-Audio Cable runs at 44100 Hz or 48000 Hz, not 16000 Hz.

Run the audio diagnostic:
```powershell
python check_audio.py
```

This scans all devices, shows live RMS levels, and tells you which device has active audio.
If the Cable is silent, check Teams → Settings → Devices → Speaker is set to
`CABLE Input (VB-Audio Virtual Cable)`.

### Transcript is empty even though chunks were transcribed

This was a race condition in older versions where `note_manager` marked the session
inactive before `flush()` finished writing segments. Fixed in current version — ensure
you have the latest `note_manager.py` and `tray_app.py`.

### App exits with code `-1073741819`

This is a Windows access violation (segfault) from `pywhispercpp`. It is not installed
by default and not required — `openai-whisper` is the primary backend. Ignore this if
you see it in old logs. Current version probes `pywhispercpp` in a subprocess before
trusting it; if it crashes the probe, it is skipped silently.

### `openai-whisper loaded on cpu` instead of `cuda`

Either CUDA PyTorch is not installed, or `use_gpu` is `false` in config. Run:
```powershell
python -c "import torch; print(torch.cuda.is_available())"
```
If `False`: reinstall torch with the CUDA index URL:
```powershell
pip uninstall torch -y
pip install torch --index-url https://download.pytorch.org/whl/cu121
```

### Meeting detected then ended after 3 seconds

Old version bug — fixed in current `teams_monitor.py`. Meeting detection now requires
8 seconds of sustained audio before starting, and 15 seconds of silence before ending.

### Whisper model not found error

`openai-whisper` manages its own model cache — you do **not** need to download GGML files.
Ensure `whisper_model_path` is empty (`""`) in `config.json` and the model name is valid
(`large-v3`, `large`, `medium`, `small`, etc.). The model downloads automatically on first run.

---

## VoiceMeeter Split Routing

To hear Teams audio through your speakers **and** route it to Meetly simultaneously:

1. Download [VoiceMeeter Banana](https://vb-audio.com/Voicemeeter/banana.htm) (free)
2. Set Teams **Speaker** → `VoiceMeeter Input`
3. In VoiceMeeter: route the input to both your physical output AND `CABLE Input`
4. Meetly AI captures from `CABLE Output` as normal

---

## Diagnostics Tools

| Script | Purpose |
|---|---|
| `check_audio.py` | Scan all audio devices, show live RMS levels, identify which device has Teams audio |
| `check_install.bat` | Verify all required files are present |

---

## Privacy

All processing is **100% local**:
- No audio ever leaves your machine
- No API keys, accounts, or subscriptions required
- Transcripts stored only in `output\` on your disk
- Internet access only for the initial model download from Hugging Face / OpenAI

---

## Project Structure

```
meetly-ai\
  main.py                     # Entry point — path bootstrap, component wiring
  start.bat                   # Launcher (sets PYTHONPATH, cds to project dir)
  config.json                 # User settings
  requirements.txt            # Python dependencies
  install.ps1                 # Interactive Windows installer
  check_audio.py              # Audio diagnostic tool
  check_install.bat           # File presence checker
  meetly\
    __init__.py               # Package marker
    config.py                 # Config dataclass + JSON load/save
    logger.py                 # Rotating file + console logging
    audio_capture.py          # Sounddevice capture at native rate + resample to 16 kHz
    transcription_engine.py   # Whisper inference, silence gate, async queue
    teams_monitor.py          # Teams process detection + debounced audio heuristic
    note_manager.py           # Segment accumulation + TXT/SRT/JSON/MD export
    tray_app.py               # System tray UI + meeting start/stop logic
    autostart.py              # Windows Task Scheduler registration
  models\
    download-ggml-model.cmd   # GGML downloader (for pywhispercpp, not needed for openai-whisper)
  output\                     # Meeting transcripts (auto-created)
  logs\                       # Application logs (auto-created)
```

---

## License

MIT License — free for personal use.

- VB-Audio Virtual Cable: freeware ([vb-audio.com](https://vb-audio.com))
- Whisper model weights: MIT License ([OpenAI](https://github.com/openai/whisper/blob/main/LICENSE))

---

*Meetly AI is not affiliated with Microsoft, OpenAI, or VB-Audio.*
