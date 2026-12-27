"""
Teams Monitor - detects when Microsoft Teams is running and when meetings
start and end.

Detection strategy (in order of reliability):
  1. Teams log file parsing  — most reliable, gives explicit join/leave events
  2. Audio RMS on virtual cable — fallback if logs unavailable
     IMPORTANT: audio detection uses a sustained-activity requirement to avoid
     false triggers from notification sounds, ringtones, etc.

Key fixes vs original:
  - Audio-based meeting detection requires sustained activity for
    AUDIO_CONFIRM_SECONDS (default 8s) before firing meeting_start.
  - Meeting end also requires sustained silence for SILENCE_CONFIRM_SECONDS
    (default 15s) before firing meeting_end — prevents false ends from
    brief pauses in conversation.
  - AudioCapture double-start guard handled here (not just in AudioCapture).
  - Clear separation between audio-triggered and log-triggered states.
"""

import logging
import threading
import time
import re
from pathlib import Path
from datetime import datetime
from typing import Callable, Optional, Dict, Any

logger = logging.getLogger(__name__)

# Seconds of continuous audio activity required before declaring meeting started
AUDIO_CONFIRM_SECONDS = 8

# Seconds of continuous silence required before declaring meeting ended
SILENCE_CONFIRM_SECONDS = 15


class TeamsMonitor:
    """Monitors Microsoft Teams process and meeting state."""

    TEAMS_LOG_PATHS = [
        Path.home() / "AppData" / "Local" / "Packages" / "MSTeams_8wekyb3d8bbwe"
        / "LocalCache" / "Microsoft" / "MSTeams" / "Logs",
        Path.home() / "AppData" / "Roaming" / "Microsoft" / "Teams" / "logs.txt",
    ]

    RE_MEETING_START = re.compile(
        r"(joining|joined)\s+meeting|meetingId[\":\s]+([a-zA-Z0-9_\-]+)",
        re.IGNORECASE,
    )
    RE_MEETING_END = re.compile(
        r"(left|leaving|ended)\s+meeting|hangup|call\.ended",
        re.IGNORECASE,
    )
    RE_TOPIC = re.compile(r"subject[\":\s]+([\w\s]+)", re.IGNORECASE)

    def __init__(self, config):
        self.config = config
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._teams_running = False
        self._in_meeting = False

        # Debounce counters for audio-based detection
        self._audio_active_since: Optional[float] = None   # time audio went above threshold
        self._silence_since: Optional[float] = None        # time audio went below threshold

        # Callbacks
        self.on_meeting_start: Optional[Callable[[Dict[str, Any]], None]] = None
        self.on_meeting_end: Optional[Callable[[], None]] = None
        self.on_teams_launched: Optional[Callable[[], None]] = None
        self.on_teams_closed: Optional[Callable[[], None]] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._monitor_loop, daemon=True, name="TeamsMonitor"
        )
        self._thread.start()
        logger.info("TeamsMonitor started.")

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        logger.info("TeamsMonitor stopped.")

    @property
    def is_teams_running(self) -> bool:
        return self._teams_running

    @property
    def in_meeting(self) -> bool:
        return self._in_meeting

    # ------------------------------------------------------------------
    # Main monitor loop
    # ------------------------------------------------------------------

    def _monitor_loop(self):
        import psutil

        poll = self.config.teams_poll_interval
        log_pos = 0

        while not self._stop_event.is_set():
            teams_now = self._find_teams_process(psutil)

            # ---- Teams process transitions ----
            if teams_now and not self._teams_running:
                self._teams_running = True
                logger.info("Teams process detected.")
                if self.on_teams_launched:
                    self.on_teams_launched()

            elif not teams_now and self._teams_running:
                self._teams_running = False
                logger.info("Teams process gone.")
                if self._in_meeting:
                    self._fire_meeting_end()
                if self.on_teams_closed:
                    self.on_teams_closed()

            # ---- Meeting state detection ----
            if self._teams_running:
                # Try log-based detection first (most reliable)
                log_signal, log_pos = self._check_logs(log_pos)

                if log_signal == "start" and not self._in_meeting:
                    # Log explicitly says we joined — trust it immediately
                    self._reset_audio_debounce()
                    self._fire_meeting_start({"topic": "Teams Meeting", "meeting_id": ""})

                elif log_signal == "end" and self._in_meeting:
                    # Log explicitly says we left — trust it immediately
                    self._reset_audio_debounce()
                    self._fire_meeting_end()

                else:
                    # No clear log signal — fall back to sustained audio heuristic
                    self._check_audio_debounced()

            self._stop_event.wait(poll)

    # ------------------------------------------------------------------
    # Audio-based meeting detection with debouncing
    # ------------------------------------------------------------------

    def _check_audio_debounced(self):
        """
        Only fire meeting start/end after sustained audio/silence.
        A single poll showing audio activity is NOT enough — Teams plays
        sounds for notifications, ringtones, etc. We require continuous
        activity for AUDIO_CONFIRM_SECONDS before declaring a meeting started,
        and continuous silence for SILENCE_CONFIRM_SECONDS before ending it.
        """
        is_active = self._sample_audio_active()
        now = time.monotonic()

        if is_active:
            self._silence_since = None  # reset silence counter
            if not self._in_meeting:
                if self._audio_active_since is None:
                    self._audio_active_since = now
                    logger.debug("Audio detected — waiting to confirm meeting start...")
                elif (now - self._audio_active_since) >= AUDIO_CONFIRM_SECONDS:
                    # Sustained audio — real meeting
                    self._audio_active_since = None
                    self._fire_meeting_start({"topic": "Teams Meeting", "meeting_id": ""})
        else:
            self._audio_active_since = None  # reset activity counter
            if self._in_meeting:
                if self._silence_since is None:
                    self._silence_since = now
                    logger.debug("Silence detected — waiting to confirm meeting end...")
                elif (now - self._silence_since) >= SILENCE_CONFIRM_SECONDS:
                    # Sustained silence — meeting over
                    self._silence_since = None
                    self._fire_meeting_end()

    def _reset_audio_debounce(self):
        self._audio_active_since = None
        self._silence_since = None

    def _sample_audio_active(self) -> bool:
        """Sample 200ms of audio from the virtual cable and check RMS."""
        try:
            import sounddevice as sd
            import numpy as np

            devices = sd.query_devices()
            dev_idx = None
            name_lower = self.config.audio_device.lower()
            for i, d in enumerate(devices):
                if name_lower in d["name"].lower() and d["max_input_channels"] > 0:
                    dev_idx = i
                    break

            if dev_idx is None:
                return False

            snippet = sd.rec(
                int(0.2 * self.config.audio_sample_rate),
                samplerate=self.config.audio_sample_rate,
                channels=1,
                device=dev_idx,
                dtype="float32",
            )
            sd.wait()
            rms = float(np.sqrt(np.mean(snippet ** 2)))
            logger.debug(f"Audio RMS: {rms:.5f}")
            return rms > 0.005

        except Exception as e:
            logger.debug(f"Audio sample error: {e}")
            return False

    # ------------------------------------------------------------------
    # Log-based detection
    # ------------------------------------------------------------------

    def _check_logs(self, last_pos: int):
        """
        Read new Teams log lines since last_pos.
        Returns ("start" | "end" | None, new_pos).
        """
        log_file = self._find_log_file()
        if not log_file:
            return None, last_pos

        signal = None
        try:
            with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
                f.seek(last_pos)
                new_lines = f.read()
                new_pos = f.tell()

            for line in new_lines.splitlines():
                if self.RE_MEETING_START.search(line):
                    signal = "start"
                    logger.debug(f"Log meeting-start signal: {line[:120]}")
                if self.RE_MEETING_END.search(line):
                    signal = "end"
                    logger.debug(f"Log meeting-end signal: {line[:120]}")

            return signal, new_pos
        except Exception as e:
            logger.debug(f"Log parse error: {e}")
            return None, last_pos

    def _find_log_file(self) -> Optional[Path]:
        for log_path in self.TEAMS_LOG_PATHS:
            if log_path.is_file():
                return log_path
            if log_path.is_dir():
                logs = sorted(
                    log_path.glob("*.txt"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if logs:
                    return logs[0]
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _find_teams_process(self, psutil) -> bool:
        target_names = {
            self.config.teams_process_name.lower(),
            "teams.exe",
            "ms-teams.exe",
        }
        try:
            for proc in psutil.process_iter(["name"]):
                if proc.info["name"] and proc.info["name"].lower() in target_names:
                    return True
        except Exception:
            pass
        return False

    def _fire_meeting_start(self, meta_extra: Dict[str, Any]):
        if self._in_meeting:
            return  # already in a meeting — ignore duplicate signals
        self._in_meeting = True
        meta = {
            "start_time": datetime.now().isoformat(),
            "topic": meta_extra.get("topic", "Teams Meeting"),
            "meeting_id": meta_extra.get("meeting_id", ""),
        }
        logger.info(f"Meeting started: {meta}")
        if self.on_meeting_start:
            self.on_meeting_start(meta)

    def _fire_meeting_end(self):
        if not self._in_meeting:
            return  # not in a meeting — ignore duplicate signals
        self._in_meeting = False
        logger.info("Meeting ended.")
        if self.on_meeting_end:
            self.on_meeting_end()