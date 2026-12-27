"""
Configuration management for Meetly AI.
Loads/saves settings from config.json with sensible defaults.
"""

import json
import os
import logging
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional

PROJECT_ROOT = Path(__file__).parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"

logger = logging.getLogger(__name__)


@dataclass
class Config:
    # Paths
    models_dir: str = str(PROJECT_ROOT / "models")
    output_dir: str = str(PROJECT_ROOT / "output")
    logs_dir: str = str(PROJECT_ROOT / "logs")

    # Whisper model
    # NOTE: Albanian (sq) benefits from the large model for best accuracy.
    # The medium model may occasionally confuse Albanian with other Balkan languages.
    whisper_model: str = "large"                   # tiny/base/small/medium/large
    whisper_model_path: str = ""                   # auto-resolved if empty
    use_gpu: bool = True                           # enable CUDA/DirectML acceleration
    whisper_threads: int = 4                       # CPU threads for whisper.cpp
    whisper_language: str = "sq"                   # ISO 639-1 code for Albanian (Shqip)

    # Audio
    audio_device: str = "CABLE Output (VB-Audio Virtual Cable)"
    audio_sample_rate: int = 16000
    audio_chunk_seconds: float = 5.0               # seconds per transcription chunk
    audio_overlap_seconds: float = 0.5             # overlap to avoid word cut-off
    silence_threshold: float = 0.008              # RMS below this skips transcription (silence gate)

    # Virtual Cable / VoiceMeeter
    virtual_cable_enabled: bool = True
    voicemeeter_mode: bool = False                 # use VoiceMeeter instead of simple CABLE

    # Teams detection
    teams_process_name: str = "ms-teams.exe"       # new Teams; fallback: "Teams.exe"
    teams_poll_interval: float = 3.0               # seconds between process checks

    # Auto-start
    auto_start_with_teams: bool = True

    # Output
    export_txt: bool = True
    export_srt: bool = True
    export_json: bool = True
    include_timestamps: bool = True

    # UI
    show_realtime_transcript: bool = True
    minimize_to_tray: bool = True

    # Config file path (not serialized)
    _config_path: str = field(default=str(DEFAULT_CONFIG_PATH), repr=False)

    @classmethod
    def load(cls, path: Optional[str] = None) -> "Config":
        """Load config from JSON file, creating defaults if missing."""
        config_path = Path(path or DEFAULT_CONFIG_PATH)
        if config_path.exists():
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                instance = cls(**{k: v for k, v in data.items() if not k.startswith("_")})
                instance._config_path = str(config_path)
                logger.info(f"Config loaded from {config_path}")
                return instance
            except Exception as e:
                logger.warning(f"Failed to load config ({e}), using defaults.")

        instance = cls()
        instance._config_path = str(config_path)
        instance.save()
        return instance

    def save(self):
        """Persist current settings to JSON."""
        config_path = Path(self._config_path)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        logger.debug(f"Config saved to {config_path}")

    @property
    def resolved_model_path(self) -> Path:
        """Return the full path to the GGML model file."""
        if self.whisper_model_path:
            return Path(self.whisper_model_path)
        models_dir = Path(self.models_dir)
        return models_dir / f"ggml-{self.whisper_model}.bin"

    def ensure_dirs(self):
        """Create required directories if they don't exist."""
        for d in [self.models_dir, self.output_dir, self.logs_dir]:
            Path(d).mkdir(parents=True, exist_ok=True)