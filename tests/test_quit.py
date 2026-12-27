import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from meetly.config import Config
from meetly.note_manager import NoteManager


def test_quitting_while_recording_saves_the_notes(tmp_path, monkeypatch):
    if "tkinter" not in sys.modules:
        monkeypatch.setitem(sys.modules, "tkinter", MagicMock())
    from meetly.tray_app import MeetlyTrayApp

    notes = NoteManager(Config(output_dir=str(tmp_path)))
    engine = MagicMock()

    def flush():
        time.sleep(0.3)
        notes.add_transcript_segment(SimpleNamespace(text="Mirupafshim", start_ms=0, end_ms=900))

    engine.flush = flush
    app = MeetlyTrayApp(notes.config, MagicMock(), MagicMock(), engine, notes)
    app._manual_start()
    app.finish_recording()

    [exported] = tmp_path.glob("*/transcript.txt")
    assert "Mirupafshim" in exported.read_text(encoding="utf-8")
