# Meetly AI 🎙️

**Offline Albanian (Shqip) meeting transcription for Microsoft Teams on Windows.**

Meetly AI captures Teams meeting audio in real-time, transcribes it locally using
Whisper `large-v3` on [faster-whisper](https://github.com/SYSTRAN/faster-whisper), and exports timestamped transcripts,
subtitles, and notes — automatically, every meeting. No cloud, no API keys, fully private.

---

## How It Works

```
Teams audio
    → VB-Audio Virtual Cable (audio routing)
    → Meetly AI audio capture (native sample rate → resampled to 16 kHz)
    → Cut into pieces at natural pauses (Silero voice detection)
    → Whisper large-v3 on faster-whisper (local, GPU or CPU, language pinned: sq)
    → Transcript segments with exact times
    → Export: .txt / .srt / .json / .md
```

---

## Requirements

| Component | Minimum | Recommended |
|---|---|---|
| OS | Windows 10 | Windows 11 |
| Python | 3.9+ | 3.11+ |
| RAM | 8 GB | 16 GB+ |
| GPU | — | NVIDIA RTX (4 GB+ VRAM) |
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
    segmenter.py
```

### 2. Install Python dependencies

```powershell
pip install -r requirements.txt
```

This includes the NVIDIA library needed for GPU mode. PyTorch and FFmpeg are not needed.

### 3. Install VB-Audio Virtual Cable

1. Download from [https://vb-audio.com/Cable/](https://vb-audio.com/Cable/)
2. Right-click `VBCABLE_Setup_x64.exe` → **Run as Administrator**
3. Click **Install Driver** and reboot when prompted

### 4. Configure Teams audio routing

In Microsoft Teams → **Settings** → **Devices**:

| Setting | Value |
|---|---|
| **Speaker** | `CABLE Input (VB-Audio Virtual Cable)` |
| **Microphone** | your real microphone (unchanged) |

> ⚠️ Teams audio will go through the virtual cable and won't play through physical speakers.
> Use headphones, or see [VoiceMeeter split routing](#voicemeeter-split-routing) below.

### 5. Start Meetly AI

```powershell
cd C:\Users\YourName\meetly-ai
start.bat
```

Or double-click `start.bat`. The 🎙️ icon appears in the system tray.

On first start, the speech model (about 3 GB) downloads from Hugging Face into your user
cache folder. Audio recorded while the model loads is kept and transcribed afterwards.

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
  "beam_size": 5,
  "min_silence_ms": 500,
  "min_piece_seconds": 4.0,
  "max_piece_seconds": 20.0,
  "teams_poll_interval": 3.0,
  "export_txt": true,
  "export_srt": true,
  "export_json": true
}
```

| Key | Description |
|---|---|
| `whisper_model` | `large-v3` (recommended), `medium`, `small` |
| `whisper_model_path` | Folder of a converted model, such as an Albanian fine-tune. Overrides `whisper_model` |
| `use_gpu` | `true` to use CUDA GPU, `false` for CPU only |
| `whisper_language` | Always `"sq"` for Albanian. Do not change to `"auto"` |
| `audio_device` | Must match the VB-Audio Cable output device name exactly |
| `beam_size` | Candidates compared while decoding. 1 was no faster than 5 in testing |
| `min_silence_ms` | Silence that counts as a pause |
| `min_piece_seconds` | Shorter pieces wait for more speech, unless a long pause follows |
| `max_piece_seconds` | Speech without a pause is cut at this length |
| `teams_poll_interval` | How often (seconds) to check for Teams meetings |

---

## Speed

Measured on an RTX 4060 Laptop GPU (8 GB), plugged in, with 5 minutes of public Albanian
speech cut at pauses. Times are scaled up to one hour of audio.

| Setup | Time per hour of audio | Peak GPU memory |
|---|---|---|
| Previous version (openai-whisper, 8-second chunks) | about 92 min | 7.9 GB |
| faster-whisper `large-v3` | 6.7 min | 2.0 GB |

Keep the laptop plugged in. On battery, the same GPU was limited to 30 W of its 75 W.

Without an NVIDIA GPU, Meetly runs on the CPU and tells you so. `large-v3` is too slow for
live use there, so choose a smaller model:

```json
{ "whisper_model": "small", "use_gpu": false }
```

---

## Choosing a model for Albanian

`large-v3` is the recommended model. The standard `large-v3-turbo` is faster but got about a
third of Albanian words wrong in a small published test. Turbo models fine-tuned for Albanian exist and can be used after
converting them to the faster-whisper format:

```powershell
pip install "transformers[torch]"
ct2-transformers-converter --model <model name> --output_dir models\my-model --copy_files tokenizer.json preprocessor_config.json --quantization int8_float16
```

Then set `"whisper_model_path": "models\\my-model"`. Compare the result with `large-v3` on
one of your own meetings before relying on it.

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

### No transcript produced 

The audio stream opens but receives no data. This is almost always a sample rate mismatch —
the VB-Audio Cable runs at 44100 Hz or 48000 Hz, not 16000 Hz.

Run the audio diagnostic:
```powershell
python check_audio.py
```

This scans all devices, shows live RMS levels, and tells you which device has active audio.
If the Cable is silent, check Teams → Settings → Devices → Speaker is set to
`CABLE Input (VB-Audio Virtual Cable)`.

### "Meetly is running on the CPU, which is much slower"

Meetly could not use the NVIDIA GPU. The message shows the reason.

- **`cublas64_12.dll` not found:** run `pip install -r requirements.txt` again.
- **No NVIDIA GPU was found:** update the NVIDIA driver, then check that `nvidia-smi` lists the GPU.

### How fast is it on my computer?

`logs\meetly.log` shows the time taken for every piece and the backlog. The backlog should
stay close to zero during a meeting.

### Meeting detected then ended after 3 seconds

Old version bug — fixed in current `teams_monitor.py`. Meeting detection now requires
8 seconds of sustained audio before starting, and 15 seconds of silence before ending.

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
- Internet access only for the initial model download from Hugging Face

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
    segmenter.py              # Cuts audio at pauses, keeps exact positions
    transcription_engine.py   # faster-whisper model loading and transcription
    teams_monitor.py          # Teams process detection + debounced audio heuristic
    note_manager.py           # Segment accumulation + TXT/SRT/JSON/MD export
    tray_app.py               # System tray UI + meeting start/stop logic
    autostart.py              # Windows Task Scheduler registration
  tests\                      # Run with: python -m pytest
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
