import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from meetly.config import Config
from meetly.note_manager import NoteManager
from meetly.segmenter import SAMPLE_RATE
from meetly.transcription_engine import TranscriptionEngine
from tests.test_segmenter import loudness_detector, silence, speech


class FakeModel:
    def transcribe(self, audio, **options):
        self.options = options
        length = len(audio) / SAMPLE_RATE
        segment = SimpleNamespace(text=f" {length:.1f}s", start=0.0, end=length, avg_logprob=-0.1)
        return iter([segment]), None


@pytest.fixture
def engine():
    engine = TranscriptionEngine(Config())
    engine._detect = loudness_detector()
    engine._model = FakeModel()
    return engine


def feed(engine, audio):
    for i in range(0, len(audio), 1600):
        engine.feed_audio(audio[i : i + 1600])


def test_times_do_not_drift_and_the_ending_is_kept(engine):
    engine._loaded.set()
    found = []
    engine.on_transcript = found.append
    engine.start_session()
    feed(engine, np.concatenate([np.concatenate([speech(5), silence(1)])] * 100 + [speech(3)]))
    engine.flush()
    assert [s.start_ms for s in found] == [i * 6000 for i in range(101)]
    assert found[-1].end_ms == 603_000


def test_audio_recorded_while_the_model_loads_is_kept(engine):
    found = []
    engine.on_transcript = found.append
    engine.start_session()
    feed(engine, speech(5))
    threading.Timer(0.3, engine._loaded.set).start()
    engine.flush()
    assert [s.text for s in found] == ["5.0s"]


def test_flush_returns_when_the_model_cannot_load(engine):
    engine.start_session()
    feed(engine, speech(5))
    engine._load_failed.set()
    engine.flush()
    assert not engine._worker_thread.is_alive()


def test_albanian_and_limited_retries(engine):
    engine._run_model(engine._model, speech(1))
    assert engine._model.options["language"] == "sq"
    assert engine._model.options["temperature"] == [0.0, 0.2]


def test_transcript_reaches_the_exported_file(engine, tmp_path):
    engine.config.output_dir = str(tmp_path)
    notes = NoteManager(engine.config)
    engine.on_transcript = notes.add_transcript_segment
    engine._loaded.set()
    notes.start_meeting({"topic": "Test"})
    engine.start_session()
    feed(engine, speech(5))
    engine.flush()
    notes.end_meeting()
    [exported] = tmp_path.glob("*/transcript.txt")
    assert "[00:00:00] 5.0s" in exported.read_text(encoding="utf-8")


def test_settings_from_the_old_version_still_load(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"audio_chunk_seconds": 8.0, "audio_device": "My cable"}))
    assert Config.load(str(path)).audio_device == "My cable"


@pytest.mark.parametrize(
    "state, calls",
    [("complete", [True]), ("interrupted", [True, False]), ("missing", [True, False])],
)
def test_goes_online_only_when_the_model_is_missing(monkeypatch, tmp_path, state, calls):
    if state == "complete":
        (tmp_path / "model.bin").touch()
    seen = []

    def download_model(name, local_files_only=False):
        seen.append(local_files_only)
        if local_files_only and state == "missing":
            raise FileNotFoundError(name)
        return str(tmp_path)

    monkeypatch.setattr("faster_whisper.download_model", download_model)
    assert TranscriptionEngine(Config())._find_model() == str(tmp_path)
    assert seen == calls
