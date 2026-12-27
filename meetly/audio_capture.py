"""
Audio Capture - records meeting audio via VB-Audio Virtual Cable.

Key fix: captures at the device's NATIVE sample rate (typically 44100 or 48000 Hz)
then resamples down to 16000 Hz for Whisper. Requesting 16000 Hz directly from
VB-Audio Cable causes silent failure on most Windows systems because the device
does not support that rate natively.
"""

import logging
import threading
import time
import numpy as np
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Whisper always needs 16 kHz mono float32
WHISPER_RATE = 16000


class AudioCapture:

    def __init__(self, config):
        self.config = config
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.on_audio_chunk: Optional[Callable[[np.ndarray], None]] = None

        # Target chunk size for Whisper (at 16 kHz)
        self._chunk_samples_16k = int(config.audio_chunk_seconds * WHISPER_RATE)
        self._overlap_samples_16k = int(config.audio_overlap_seconds * WHISPER_RATE)

        self._buffer_16k = np.zeros(0, dtype=np.float32)
        self._native_rate: Optional[int] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        if self._thread and self._thread.is_alive():
            logger.warning("AudioCapture already running.")
            return
        self._stop_event.clear()
        self._buffer_16k = np.zeros(0, dtype=np.float32)
        self._thread = threading.Thread(
            target=self._capture_loop, daemon=True, name="AudioCapture"
        )
        self._thread.start()
        logger.info("AudioCapture started.")

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._buffer_16k = np.zeros(0, dtype=np.float32)
        logger.info("AudioCapture stopped.")

    # ------------------------------------------------------------------
    # Capture loop
    # ------------------------------------------------------------------

    def _capture_loop(self):
        try:
            self._capture_sounddevice()
        except Exception as e:
            logger.error(f"Audio capture failed: {e}", exc_info=True)

    def _capture_sounddevice(self):
        import sounddevice as sd

        device_name = self.config.audio_device
        devices = sd.query_devices()
        dev_idx = self._find_device(devices, device_name)
        if dev_idx is None:
            raise RuntimeError(f"Audio device not found: {device_name!r}")

        dev_info = devices[dev_idx]
        native_rate = int(dev_info["default_samplerate"])
        self._native_rate = native_rate

        logger.info(
            f"Capturing from [{dev_idx}] {dev_info['name']} "
            f"at native rate {native_rate} Hz → resampling to {WHISPER_RATE} Hz"
        )

        # 100 ms blocks at native rate
        blocksize = int(0.1 * native_rate)

        def _callback(indata, frames, time_info, status):
            if status:
                logger.debug(f"Audio stream status: {status}")
            # Mix to mono, take native-rate samples
            if indata.shape[1] > 1:
                mono = indata.mean(axis=1).astype(np.float32)
            else:
                mono = indata[:, 0].astype(np.float32)
            # Resample to 16 kHz
            resampled = _resample(mono, native_rate, WHISPER_RATE)
            self._ingest_samples(resampled)

        with sd.InputStream(
            device=dev_idx,
            channels=min(dev_info["max_input_channels"], 2),
            samplerate=native_rate,
            dtype="float32",
            blocksize=blocksize,
            callback=_callback,
        ):
            logger.info("sounddevice stream open.")
            while not self._stop_event.is_set():
                time.sleep(0.1)

        logger.info("sounddevice stream closed.")

    # ------------------------------------------------------------------
    # Buffering and chunking (operates at 16 kHz)
    # ------------------------------------------------------------------

    def _ingest_samples(self, samples_16k: np.ndarray):
        """Accumulate 16 kHz samples and emit fixed-size chunks to Whisper."""
        self._buffer_16k = np.concatenate([self._buffer_16k, samples_16k])

        while len(self._buffer_16k) >= self._chunk_samples_16k:
            chunk = self._buffer_16k[: self._chunk_samples_16k].copy()
            self._buffer_16k = self._buffer_16k[
                self._chunk_samples_16k - self._overlap_samples_16k :
            ]
            logger.debug(
                f"Emitting chunk: {len(chunk)} samples "
                f"({len(chunk)/WHISPER_RATE:.1f}s), "
                f"RMS={np.sqrt(np.mean(chunk**2)):.4f}"
            )
            if self.on_audio_chunk:
                try:
                    self.on_audio_chunk(chunk)
                except Exception as e:
                    logger.error(f"on_audio_chunk callback error: {e}", exc_info=True)
            else:
                logger.warning("on_audio_chunk is None — chunk discarded! Check wiring in main.py.")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _find_device(self, devices, name: str) -> Optional[int]:
        name_lower = name.lower()
        for i, d in enumerate(devices):
            if name_lower in d["name"].lower() and d["max_input_channels"] > 0:
                return i
        return None

    @staticmethod
    def list_input_devices() -> list:
        try:
            import sounddevice as sd
            devices = sd.query_devices()
            return [
                {
                    "index": i,
                    "name": d["name"],
                    "channels": d["max_input_channels"],
                    "default_samplerate": d["default_samplerate"],
                }
                for i, d in enumerate(devices)
                if d["max_input_channels"] > 0
            ]
        except Exception as e:
            logger.error(f"Cannot list audio devices: {e}")
            return []


# ------------------------------------------------------------------
# Resampling (no external dependency — pure numpy)
# ------------------------------------------------------------------

def _resample(samples: np.ndarray, from_rate: int, to_rate: int) -> np.ndarray:
    """
    Resample a 1-D float32 array from from_rate to to_rate using
    linear interpolation. Good enough for speech; no scipy needed.
    """
    if from_rate == to_rate:
        return samples
    # Number of output samples
    n_out = int(len(samples) * to_rate / from_rate)
    if n_out == 0:
        return np.zeros(0, dtype=np.float32)
    # Positions in the input array corresponding to each output sample
    x_old = np.linspace(0, len(samples) - 1, n_out)
    x_int = x_old.astype(np.int32)
    x_frac = (x_old - x_int).astype(np.float32)
    # Clamp so we don't go out of bounds on the last sample
    x_int_next = np.minimum(x_int + 1, len(samples) - 1)
    resampled = samples[x_int] * (1.0 - x_frac) + samples[x_int_next] * x_frac
    return resampled.astype(np.float32)