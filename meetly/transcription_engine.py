"""
Transcription Engine - offline Albanian (Shqip) ASR via Whisper.

Backend priority:
  1. openai-whisper  — most reliable on Windows
  2. pywhispercpp    — faster but probe-tested first to catch segfaults
  3. whisper.cpp binary subprocess

Albanian tuning:
  - language always forced to "sq"
  - beam_size=5 at inference time
  - fp16=False for CPU safety

Key fixes:
  - Audio queue is fully drained and recreated on each session start
    so stale None sentinels from flush() never kill the next session
  - _stop_event is always cleared before starting worker
  - Detailed logging of every chunk received and transcribed
"""

import logging
import threading
import queue
import wave
import os
import sys
import subprocess
import tempfile
import json
import numpy as np
from pathlib import Path
from typing import Callable, Optional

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


# ---------------------------------------------------------------------------
# Subprocess probe — load pywhispercpp in a child process to detect crashes
# ---------------------------------------------------------------------------
_PROBE_SCRIPT = """
import sys
model_path = sys.argv[1]
try:
    from pywhispercpp.model import Model
    m = Model(model_path, n_threads=1)
    print("OK")
except Exception as e:
    print(f"FAIL: {e}")
    sys.exit(1)
"""

def _probe_pywhispercpp(model_path: str, timeout: int = 60) -> bool:
    try:
        result = subprocess.run(
            [sys.executable, "-c", _PROBE_SCRIPT, model_path],
            capture_output=True, text=True, timeout=timeout
        )
        if result.returncode == 0 and "OK" in result.stdout:
            logger.info("pywhispercpp probe: OK")
            return True
        logger.warning(f"pywhispercpp probe failed: {result.stdout.strip()} {result.stderr.strip()[:200]}")
        return False
    except Exception as e:
        logger.warning(f"pywhispercpp probe error: {e}")
        return False


class TranscriptionEngine:

    def __init__(self, config):
        self.config = config
        self._model = None
        self._backend: Optional[str] = None
        self._loaded = threading.Event()
        self._loading = False
        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue = queue.Queue(maxsize=200)
        self._worker_thread: Optional[threading.Thread] = None
        self._session_offset_ms = 0
        self._cpp_binary: Optional[str] = None
        self._model_path_str: Optional[str] = None
        self._chunks_received = 0
        self._chunks_transcribed = 0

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

        logger.info(f"Loading Whisper model: {self.config.whisper_model}")

        # Try openai-whisper first — it manages its own model cache and does
        # NOT need a GGML file. Only fall back to pywhispercpp/subprocess if
        # openai-whisper is not installed, as those need the GGML file.
        if self._try_load_openai_whisper():
            self._backend = "openai-whisper"
        else:
            # GGML backends need the model file on disk
            model_path = Path(self.config.resolved_model_path)
            if not model_path.exists():
                msg = (
                    f"openai-whisper not available and GGML model not found: {model_path}\n"
                    "Either install openai-whisper:  pip install openai-whisper\n"
                    "Or download the GGML model:     models\\download-ggml-model.cmd large"
                )
                logger.error(msg)
                if self.on_error:
                    self.on_error(msg)
                self._loading = False
                return
            self._model_path_str = str(model_path)
            if self._try_load_pywhispercpp(model_path):
                self._backend = "pywhispercpp"
            elif self._try_find_cpp_binary(model_path):
                self._backend = "subprocess"
            else:
                msg = (
                    "No Whisper backend available.\n"
                    "Install openai-whisper:  pip install openai-whisper\n"
                    "Or torch for GPU:        pip install torch --index-url https://download.pytorch.org/whl/cu121"
                )
                logger.error(msg)
                if self.on_error:
                    self.on_error(msg)
                self._loading = False
                return

        logger.info(f"Whisper ready — backend: {self._backend}")
        self._loaded.set()
        self._loading = False
        if self.on_model_loaded:
            self.on_model_loaded(self._backend)

    def _try_load_openai_whisper(self) -> bool:
        try:
            import whisper  # type: ignore
            import torch     # type: ignore

            cuda_available = torch.cuda.is_available()
            if cuda_available:
                gpu_name = torch.cuda.get_device_name(0)
                logger.info(f"CUDA available: {gpu_name}")
            else:
                logger.warning(
                    "CUDA not available — running on CPU. "
                    "For GPU: pip install torch --index-url https://download.pytorch.org/whl/cu121"
                )

            devices = ["cuda", "cpu"] if (self.config.use_gpu and cuda_available) else ["cpu"]
            logger.info(f"Loading via openai-whisper on {devices[0]} "
                        f"(large model takes ~15s on GPU, ~60s on CPU)...")

            for device in devices:
                try:
                    self._model = whisper.load_model(self.config.whisper_model, device=device)
                    logger.info(f"openai-whisper loaded on {device}")
                    return True
                except Exception as e:
                    logger.warning(f"openai-whisper {device} failed: {e}")
            return False
        except ImportError:
            logger.info("openai-whisper not installed.")
            return False
        except Exception as e:
            logger.warning(f"openai-whisper error: {e}")
            return False

    def _try_load_pywhispercpp(self, model_path: Path) -> bool:
        try:
            from pywhispercpp.model import Model  # type: ignore  # noqa
        except ImportError:
            return False
        logger.info("Probing pywhispercpp...")
        if not _probe_pywhispercpp(str(model_path)):
            return False
        try:
            from pywhispercpp.model import Model
            self._model = Model(str(model_path), n_threads=self.config.whisper_threads)
            logger.info("pywhispercpp loaded.")
            return True
        except Exception as e:
            logger.warning(f"pywhispercpp load failed: {e}")
            return False

    def _try_find_cpp_binary(self, model_path: Path) -> bool:
        import shutil
        for name in ["whisper-cpp", "whisper", "main"]:
            if shutil.which(name):
                self._cpp_binary = name
                self._model = str(model_path)
                return True
        local = Path(__file__).resolve().parent.parent / "bin" / "whisper.exe"
        if local.exists():
            self._cpp_binary = str(local)
            self._model = str(model_path)
            return True
        return False

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def start_session(self):
        """
        Start a new transcription session.
        IMPORTANT: fully reset queue and stop_event so no stale state
        from a previous session (sentinel None, leftover chunks) bleeds in.
        """
        # Stop any existing worker cleanly
        if self._worker_thread and self._worker_thread.is_alive():
            self._stop_event.set()
            self._worker_thread.join(timeout=5)

        # Fresh queue — discard everything from previous session including
        # any stale None sentinels left by flush()
        self._audio_queue = queue.Queue(maxsize=200)
        self._stop_event.clear()
        self._session_offset_ms = 0
        self._chunks_received = 0
        self._chunks_transcribed = 0

        self._worker_thread = threading.Thread(
            target=self._worker_loop, daemon=True, name="TranscriptionWorker"
        )
        self._worker_thread.start()
        logger.info("Transcription session started (fresh queue).")

    def stop(self):
        self._stop_event.set()
        try:
            self._audio_queue.put_nowait(None)
        except queue.Full:
            pass
        if self._worker_thread:
            self._worker_thread.join(timeout=10)
        logger.info("Transcription engine stopped.")

    def flush(self):
        """
        Signal worker to finish all remaining chunks then exit.
        Waits as long as needed — timeout is calculated from queue depth so
        export never happens before transcription is complete.
        """
        pending = self._audio_queue.qsize()
        logger.info(f"Flush requested — {pending} chunks still in queue.")

        try:
            self._audio_queue.put(None, timeout=2)
        except queue.Full:
            pass

        if self._worker_thread and self._worker_thread.is_alive():
            # Give each pending chunk 30s to transcribe (GPU ~3s, CPU ~30s)
            # Plus a 30s base buffer. Never less than 60s.
            per_chunk_timeout = 30
            timeout = max(60, pending * per_chunk_timeout + 30)
            logger.info(f"Waiting up to {timeout}s for {pending} chunks to finish...")
            self._worker_thread.join(timeout=timeout)
            if self._worker_thread.is_alive():
                logger.warning(
                    f"Flush timed out after {timeout}s — "
                    f"{self._chunks_received - self._chunks_transcribed} chunks may be lost."
                )

        logger.info(
            f"Transcription engine flushed. "
            f"Chunks received: {self._chunks_received}, transcribed: {self._chunks_transcribed}"
        )

    def feed_audio(self, samples: np.ndarray):
        """Receive a PCM float32 chunk from AudioCapture."""
        if not self._loaded.is_set():
            logger.debug("Model not ready — dropping audio chunk.")
            return
        if self._stop_event.is_set():
            logger.debug("Session stopped — dropping audio chunk.")
            return
        self._chunks_received += 1
        try:
            self._audio_queue.put_nowait(samples)
            logger.debug(f"Chunk {self._chunks_received} queued "
                         f"(queue size: {self._audio_queue.qsize()})")
        except queue.Full:
            logger.warning(f"Transcription queue full — dropping chunk {self._chunks_received}.")

    # ------------------------------------------------------------------
    # Worker loop
    # ------------------------------------------------------------------

    def _worker_loop(self):
        chunk_ms = int(self.config.audio_chunk_seconds * 1000)
        logger.info("Transcription worker started — waiting for audio chunks...")

        while not self._stop_event.is_set():
            try:
                samples = self._audio_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if samples is None:  # flush sentinel
                logger.info("Flush sentinel received — worker exiting.")
                break

            # --- Silence gate ---
            # Skip chunks that are below the RMS threshold to avoid
            # Whisper hallucinating on silence (e.g. repeating "Shqiptare").
            rms = float(np.sqrt(np.mean(samples ** 2)))
            silence_threshold = getattr(self.config, 'silence_threshold', 0.008)
            if rms < silence_threshold:
                logger.debug(f"Skipping silent chunk (RMS={rms:.5f} < {silence_threshold})")
                self._session_offset_ms += chunk_ms
                continue

            logger.debug(f"Processing chunk (samples={len(samples)}, "
                         f"duration={len(samples)/self.config.audio_sample_rate:.1f}s, "
                         f"RMS={rms:.4f})")
            try:
                segments = self._transcribe(samples)
                self._chunks_transcribed += 1
            except Exception as e:
                logger.error(f"Transcription error on chunk {self._chunks_transcribed+1}: {e}",
                             exc_info=True)
                self._session_offset_ms += chunk_ms
                continue

            if not segments:
                logger.debug("Chunk produced no transcript segments (silence or unclear audio).")
            for seg in segments:
                seg.start_ms += self._session_offset_ms
                seg.end_ms   += self._session_offset_ms
                if seg.text:
                    logger.info(f"[{seg.start_ms//60000:02d}:{seg.start_ms//1000%60:02d}] {seg.text}")
                    if self.on_transcript:
                        self.on_transcript(seg)

            self._session_offset_ms += chunk_ms

        logger.info(f"Worker done. Chunks transcribed: {self._chunks_transcribed}")

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def _transcribe(self, samples: np.ndarray) -> list:
        if self._backend == "openai-whisper":
            return self._transcribe_openai(samples)
        if self._backend == "pywhispercpp":
            return self._transcribe_pywhispercpp(samples)
        if self._backend == "subprocess":
            return self._transcribe_subprocess(samples)
        return []

    def _transcribe_openai(self, samples: np.ndarray) -> list:
        lang = self.config.whisper_language if self.config.whisper_language != "auto" else "sq"
        result = self._model.transcribe(
            samples,
            language=lang,
            beam_size=5,
            best_of=5,
            fp16=False,
        )
        return [
            TranscriptSegment(
                text=seg.get("text", ""),
                start_ms=int(seg["start"] * 1000),
                end_ms=int(seg["end"] * 1000),
                confidence=seg.get("avg_logprob", 0.0),
            )
            for seg in result.get("segments", [])
        ]

    def _transcribe_pywhispercpp(self, samples: np.ndarray) -> list:
        lang = self.config.whisper_language if self.config.whisper_language != "auto" else "sq"
        try:
            results = self._model.transcribe(samples, language=lang, beam_size=5)
        except TypeError:
            try:
                self._model.params.language = lang
            except Exception:
                pass
            results = self._model.transcribe(samples)
        return [
            TranscriptSegment(
                text=getattr(seg, "text", ""),
                start_ms=int(getattr(seg, "t0", 0) * 10),
                end_ms=int(getattr(seg, "t1", 0) * 10),
            )
            for seg in results
        ]

    def _transcribe_subprocess(self, samples: np.ndarray) -> list:
        lang = self.config.whisper_language if self.config.whisper_language != "auto" else "sq"
        tmp_wav = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                tmp_wav = f.name
            _write_wav(tmp_wav, samples, self.config.audio_sample_rate)
            cmd = [
                self._cpp_binary, "-m", self._model, "-f", tmp_wav,
                "-l", lang, "--beam-size", "5", "--output-json",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if result.returncode != 0:
                logger.error(f"whisper.cpp error: {result.stderr[:300]}")
                return []
            out_json = tmp_wav + ".json"
            if os.path.exists(out_json):
                with open(out_json) as jf:
                    data = json.load(jf)
                os.unlink(out_json)
                return [
                    TranscriptSegment(
                        text=s.get("text", ""),
                        start_ms=s.get("timestamps", {}).get("from_ms", 0),
                        end_ms=s.get("timestamps", {}).get("to_ms", 0),
                    )
                    for s in data.get("transcription", [])
                ]
            return [
                TranscriptSegment(text=l, start_ms=0, end_ms=0)
                for l in result.stdout.strip().splitlines() if l.strip()
            ]
        finally:
            if tmp_wav and os.path.exists(tmp_wav):
                os.unlink(tmp_wav)

    @property
    def is_ready(self) -> bool:
        return self._loaded.is_set()

    @property
    def backend(self) -> Optional[str]:
        return self._backend


def _write_wav(path: str, samples: np.ndarray, sample_rate: int):
    samples_16 = np.clip(samples, -1.0, 1.0)
    samples_16 = (samples_16 * 32767).astype(np.int16)
    with wave.open(path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples_16.tobytes())