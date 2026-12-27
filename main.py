"""
Meetly AI - Main Entry Point
Offline Albanian (Shqip) meeting transcription for Microsoft Teams
"""

import sys
import os
import logging
import signal
import threading
from pathlib import Path


def _bootstrap_path():
    try:
        root = Path(__file__).resolve().parent
        if (root / "meetly" / "__init__.py").exists():
            return root
    except Exception:
        pass
    for p in os.environ.get("PYTHONPATH", "").split(os.pathsep):
        candidate = Path(p)
        if (candidate / "meetly" / "__init__.py").exists():
            return candidate
    for candidate in [Path.cwd(), Path.cwd().parent]:
        if (candidate / "meetly" / "__init__.py").exists():
            return candidate
    return None


PROJECT_ROOT = _bootstrap_path()

if PROJECT_ROOT is None:
    print("FATAL: Cannot locate the 'meetly' package.")
    print(f"  __file__  = {__file__}")
    print(f"  CWD       = {os.getcwd()}")
    sys.exit(1)

project_root_str = str(PROJECT_ROOT)
if project_root_str not in sys.path:
    sys.path.insert(0, project_root_str)

os.chdir(PROJECT_ROOT)

from meetly.config import Config
from meetly.logger import setup_logging
from meetly.tray_app import MeetlyTrayApp
from meetly.teams_monitor import TeamsMonitor
from meetly.audio_capture import AudioCapture
from meetly.transcription_engine import TranscriptionEngine
from meetly.note_manager import NoteManager


def main():
    setup_logging()
    logger = logging.getLogger(__name__)
    logger.info(f"Starting Meetly AI | root: {PROJECT_ROOT}")

    config = Config.load()
    config.ensure_dirs()

    # Initialise components
    note_manager         = NoteManager(config)
    transcription_engine = TranscriptionEngine(config)
    audio_capture        = AudioCapture(config)
    teams_monitor        = TeamsMonitor(config)

    # Wire audio → transcription (this must always be set)
    audio_capture.on_audio_chunk = transcription_engine.feed_audio

    # MeetlyTrayApp owns ALL meeting event wiring.
    # Do NOT also set teams_monitor.on_meeting_start here — tray_app sets it
    # in its constructor and that would create a double-callback race.
    app = MeetlyTrayApp(
        config=config,
        teams_monitor=teams_monitor,
        audio_capture=audio_capture,
        transcription_engine=transcription_engine,
        note_manager=note_manager,
    )

    # Transcript lines go to the notes and the live window. The app wraps
    # add_transcript_segment in its constructor, so this must come after it.
    transcription_engine.on_transcript = note_manager.add_transcript_segment

    # Load model in background — tray shows immediately while model loads
    threading.Thread(
        target=transcription_engine.load_model, daemon=True, name="ModelLoader"
    ).start()

    def _shutdown(sig=None, frame=None):
        logger.info("Shutting down Meetly AI...")
        teams_monitor.stop()  # first, so no new recording starts
        app.finish_recording()
        audio_capture.stop()
        transcription_engine.stop()
        app.stop()

    signal.signal(signal.SIGINT,  _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        teams_monitor.start()
        app.run()  # blocks until quit
    except KeyboardInterrupt:
        pass
    finally:
        _shutdown()

    logger.info("Meetly AI stopped.")


if __name__ == "__main__":
    main()