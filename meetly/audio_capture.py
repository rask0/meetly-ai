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

        # Called about ten times a second with 16 kHz mono float32 audio
        self.on_audio_chunk: Optional[Callable[[np.ndarray], None]] = None


    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        if self._thread and self._thread.is_alive():
            logger.warning("AudioCapture already running.")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._capture_loop, daemon=True, name="AudioCapture"
        )
        self._thread.start()
        logger.info("AudioCapture started.")

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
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

        logger.info(
            f"Capturing from [{dev_idx}] {dev_info['name']} "
            f"at native rate {native_rate} Hz → resampling to {WHISPER_RATE} Hz"
        )

        # 100 ms blocks at native rate
        blocksize = int(0.1 * native_rate)
        resampler = Resampler(native_rate)

        def _callback(indata, frames, time_info, status):
            if status:
                logger.debug(f"Audio stream status: {status}")
            # Mix to mono, take native-rate samples
            if indata.shape[1] > 1:
                mono = indata.mean(axis=1).astype(np.float32)
            else:
                mono = indata[:, 0].astype(np.float32)
            # Resample to 16 kHz
            resampled = resampler.process(mono)
            if self.on_audio_chunk:
                self.on_audio_chunk(resampled)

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
# Resampling (no external dependency - pure numpy)
# ------------------------------------------------------------------

class Resampler:
    """
    Converts a live stream to 16 kHz, block by block without seams.

    Sounds above 8 kHz do not fit in 16 kHz audio and would come back as
    distortion inside the speech range, so they are filtered out first.
    """

    TAPS = 129
    CUTOFF_HZ = 7200

    def __init__(self, from_rate: int, to_rate: int = WHISPER_RATE):
        self._passthrough = from_rate == to_rate
        self._step = from_rate / to_rate
        n = np.arange(self.TAPS) - (self.TAPS - 1) / 2
        cutoff = 2 * self.CUTOFF_HZ / from_rate
        kernel = np.sinc(cutoff * n) * np.hamming(self.TAPS)
        self._kernel = (kernel / kernel.sum()).astype(np.float32)
        self._history = np.zeros(self.TAPS - 1, dtype=np.float32)
        self._last = np.zeros(1, dtype=np.float32)  # last filtered sample of the previous block
        self._position = 1.0                        # next output, counted from _last

    def process(self, samples: np.ndarray) -> np.ndarray:
        if self._passthrough or not len(samples):
            return samples
        padded = np.concatenate([self._history, samples])
        self._history = padded[-(self.TAPS - 1):]
        filtered = np.concatenate([self._last, np.convolve(padded, self._kernel, mode="valid")])
        self._last = filtered[-1:]

        end = len(filtered) - 1
        count = max(0, int(np.ceil((end - self._position) / self._step)))
        positions = self._position + self._step * np.arange(count)
        self._position += self._step * count - end
        return np.interp(positions, np.arange(len(filtered)), filtered).astype(np.float32)
