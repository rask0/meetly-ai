"""
Transcription Engine - offline Albanian (Shqip) speech recognition.

Uses faster-whisper, which runs the same Whisper models as openai-whisper in
less time and with less GPU memory.

Audio arrives in small blocks. A worker thread cuts them into pieces at pauses
(see segmenter.py), transcribes each piece and reports the text with its exact
position in the recording.
"""

import importlib.util
import logging
import os
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np

from meetly.segmenter import SAMPLE_RATE, Segmenter, silero_detector

logger = logging.getLogger(__name__)


class TranscriptSegment:
    __slots__ = ("text", "start_ms", "end_ms", "confidence")

    def __init__(self, text: str, start_ms: int, end_ms: int, confidence: float = 1.0):
        self.text = text.strip()
        self.start_ms = start_ms
        self.end_ms = end_ms
        self.confidence = confidence

    def __repr__(self):
        return f"[{self.start_ms}ms] {self.text!r}"


def _add_cuda_libraries():
    """Let Windows find the cuBLAS DLLs installed by the nvidia-cublas-cu12 package."""
    if sys.platform != "win32":
        return
    spec = importlib.util.find_spec("nvidia")
    for root in (spec.submodule_search_locations or []) if spec else []:
        folder = Path(root) / "cublas" / "bin"
        if folder.is_dir():
            os.add_dll_directory(str(folder))
            os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"


class TranscriptionEngine:

    def __init__(self, config):
        self.config = config
        self._model = None
        self._detect = None
        self._backend: Optional[str] = None
        self._loaded = threading.Event()
        self._load_failed = threading.Event()
        self._loading = False
        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._samples_received = 0
        self._samples_done = 0

        self.on_transcript: Optional[Callable[[TranscriptSegment], None]] = None
        self.on_model_loaded: Optional[Callable[[str], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

    # ------------------------------------------------------------------
    # Model loading
    # ------------------------------------------------------------------

    def load_model(self):
        if self._loading or self._loaded.is_set():
            return
        self._loading = True
        self._load_failed.clear()
        try:
            self._load()
        except Exception as e:
            logger.error(f"Could not load the speech model: {e}", exc_info=True)
            self._load_failed.set()
            self._report_error(f"Could not load the speech model:\n{e}")
        finally:
            self._loading = False

    def _load(self):
        _add_cuda_libraries()
        import ctranslate2
        from faster_whisper import WhisperModel

        self._detect = silero_detector(self.config.min_silence_ms)
        name = self._find_model()

        def load(device: str, compute_type: str):
            logger.info(f"Loading {name} with faster-whisper on {device} ({compute_type})...")
            started = time.monotonic()
            model = WhisperModel(
                name, device=device, compute_type=compute_type,
                cpu_threads=self.config.whisper_threads,
            )
            # A missing CUDA library only shows up on the first transcription.
            self._run_model(model, np.zeros(SAMPLE_RATE, dtype=np.float32))
            self._model = model
            self._backend = f"faster-whisper, {device}"
            logger.info(f"Model ready on {device} in {time.monotonic() - started:.1f}s")

        gpu_problem = None
        if self.config.use_gpu:
            if ctranslate2.get_cuda_device_count() > 0:
                try:
                    load("cuda", "int8_float16")
                except Exception as e:
                    gpu_problem = str(e)
            else:
                gpu_problem = "No NVIDIA GPU was found."

        if self._model is None:
            if gpu_problem:
                logger.warning(f"GPU not usable, falling back to CPU: {gpu_problem}")
            load("cpu", "int8")

        self._loaded.set()
        if self.on_model_loaded:
            self.on_model_loaded(self._backend)
        if gpu_problem:
            self._report_error(
                f"Meetly is running on the CPU, which is much slower.\n\nReason: {gpu_problem}"
            )

    def _find_model(self) -> str:
        """Folder of the speech model. Goes online only if it is not on this computer."""
        from faster_whisper import download_model

        name = self.config.whisper_model_path or self.config.whisper_model
        if os.path.isdir(name):
            return name
        try:
            folder = download_model(name, local_files_only=True)
            # An interrupted download leaves a folder without the model itself.
            if (Path(folder) / "model.bin").exists():
                return folder
        except Exception as e:
            logger.debug(f"No local copy of {name}: {e}")
        logger.info(f"Downloading the {name} speech model (once, large-v3 is about 3 GB)...")
        return download_model(name)

    def _report_error(self, message: str):
        if self.on_error:
            self.on_error(message)

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def start_session(self):
        """Start a new session with an empty queue and the clock at zero."""
        if self._worker_thread and self._worker_thread.is_alive():
            self._stop_event.set()
            self._worker_thread.join(timeout=5)

        # New objects, so a worker that is still finishing cannot touch this session.
        self._audio_queue = queue.Queue()
        self._stop_event = threading.Event()
        self._samples_received = 0
        self._samples_done = 0

        self._worker_thread = threading.Thread(
            target=self._worker_loop, args=(self._audio_queue, self._stop_event),
            daemon=True, name="TranscriptionWorker",
        )
        self._worker_thread.start()
        logger.info("Transcription session started.")

    def stop(self):
        self._stop_event.set()
        if self._worker_thread:
            self._worker_thread.join(timeout=10)
        logger.info("Transcription engine stopped.")

    def flush(self):
        """Transcribe everything recorded so far, then end the session."""
        worker = self._worker_thread
        if not worker or not worker.is_alive():
            return
        self._audio_queue.put(None)

        # Generous enough for CPU mode and for a model that is still loading.
        backlog = self._backlog_seconds()
        timeout = 300 + 5 * backlog
        logger.info(f"Finishing {backlog:.0f}s of audio...")
        worker.join(timeout=timeout)
        if worker.is_alive():
            logger.warning(
                f"Not finished after {timeout:.0f}s; about "
                f"{self._backlog_seconds():.0f}s of audio is missing from the transcript."
            )

    def feed_audio(self, samples: np.ndarray):
        """Receive 16 kHz mono float32 audio. Audio is kept while the model loads."""
        if self._stop_event.is_set() or self._load_failed.is_set():
            return
        self._samples_received += len(samples)
        self._audio_queue.put(samples)

    def _backlog_seconds(self) -> float:
        return max(0, self._samples_received - self._samples_done) / SAMPLE_RATE

    # ------------------------------------------------------------------
    # Worker loop
    # ------------------------------------------------------------------

    def _worker_loop(self, audio_queue: queue.Queue, stop_event: threading.Event):
        while not self._loaded.wait(timeout=0.5):
            if stop_event.is_set() or self._load_failed.is_set():
                return

        segmenter = Segmenter(
            self._detect,
            min_seconds=self.config.min_piece_seconds,
            max_seconds=self.config.max_piece_seconds,
        )
        while not stop_event.is_set():
            try:
                samples = audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            pieces = segmenter.finish() if samples is None else segmenter.add(samples)
            for start, audio in pieces:
                if stop_event.is_set():
                    return
                self._process_piece(start, audio)
            if samples is None:
                logger.info("All audio transcribed.")
                return
            self._samples_done += len(samples)

    def _process_piece(self, start: int, audio: np.ndarray):
        started = time.monotonic()
        try:
            segments = self._run_model(self._model, audio)
        except Exception as e:
            logger.error(f"Transcription error at {start / SAMPLE_RATE:.0f}s: {e}", exc_info=True)
            return
        logger.info(
            f"Transcribed {len(audio) / SAMPLE_RATE:.1f}s of audio in "
            f"{time.monotonic() - started:.2f}s (backlog {self._backlog_seconds():.1f}s)"
        )
        start_ms = start * 1000 // SAMPLE_RATE
        for seg in segments:
            seg.start_ms += start_ms
            seg.end_ms += start_ms
            if seg.text and self.on_transcript:
                self.on_transcript(seg)

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def _run_model(self, model, audio: np.ndarray) -> List[TranscriptSegment]:
        lang = self.config.whisper_language
        segments, _ = model.transcribe(
            audio,
            language="sq" if lang == "auto" else lang,
            beam_size=self.config.beam_size,
            # Whisper's default retries an unclear piece up to five times.
            temperature=[0.0, 0.2],
            # Stops one mistake from repeating through the rest of the meeting.
            condition_on_previous_text=False,
        )
        # transcribe() is lazy: the work happens while reading the segments.
        return [
            TranscriptSegment(
                text=seg.text,
                start_ms=int(seg.start * 1000),
                end_ms=int(seg.end * 1000),
                confidence=seg.avg_logprob,
            )
            for seg in segments
        ]

    @property
    def is_ready(self) -> bool:
        return self._loaded.is_set()

    @property
    def backend(self) -> Optional[str]:
        return self._backend
