"""
Segmenter - cuts a live audio stream into pieces at natural pauses.

Whisper pads every piece to 30 seconds, so many short fixed-length chunks waste
most of the work, and a cut in the middle of a word loses that word. This class
buffers audio and releases a piece when the speaker pauses. Pieces never
overlap, and each one carries its exact start position in the recording.
"""

from typing import Callable, List, Optional, Tuple

import numpy as np

SAMPLE_RATE = 16000

# (start_sample, samples)
Piece = Tuple[int, np.ndarray]
# audio -> [(start, end), ...] in samples. A speech span that reaches the end of
# the audio is still in progress.
SpeechDetector = Callable[[np.ndarray], List[Tuple[int, int]]]


def silero_detector(min_silence_ms: int) -> SpeechDetector:
    """Speech detector based on the Silero model bundled with faster-whisper."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    options = VadOptions(min_silence_duration_ms=min_silence_ms, speech_pad_ms=200)

    def detect(audio: np.ndarray) -> List[Tuple[int, int]]:
        return [(s["start"], s["end"]) for s in get_speech_timestamps(audio, options)]

    return detect


class Segmenter:
    CHECK_SECONDS = 0.5       # how often to look for a pause
    LONG_PAUSE_SECONDS = 1.5  # after this much silence, release even a short piece
    KEEP_SECONDS = 0.5        # silence kept so the start of the next word survives
    CUT_SEARCH_SECONDS = 5.0  # where to look for a quiet spot in non-stop speech

    def __init__(self, detect: SpeechDetector, min_seconds: float, max_seconds: float):
        self._detect = detect
        self._min = int(min_seconds * SAMPLE_RATE)
        self._max = int(max_seconds * SAMPLE_RATE)
        self._check = int(self.CHECK_SECONDS * SAMPLE_RATE)
        self._long_pause = int(self.LONG_PAUSE_SECONDS * SAMPLE_RATE)
        self._keep = int(self.KEEP_SECONDS * SAMPLE_RATE)
        self._buffer = np.zeros(0, dtype=np.float32)
        self._offset = 0      # position of buffer[0] in the recording
        self._unchecked = 0   # samples added since the last look

    def add(self, samples: np.ndarray) -> List[Piece]:
        """Add audio and return the pieces that are now complete."""
        self._buffer = np.concatenate([self._buffer, samples])
        self._unchecked += len(samples)
        if self._unchecked < self._check:
            return []
        self._unchecked = 0
        pieces = []
        while (piece := self._next_piece()) is not None:
            pieces.append(piece)
        return pieces

    def finish(self) -> List[Piece]:
        """Return the speech still in the buffer. Call when recording stops."""
        pieces = []
        while (piece := self._next_piece()) is not None:
            pieces.append(piece)
        spans = self._detect(self._buffer) if len(self._buffer) else []
        if spans:
            pieces.append(self._take(spans[0][0], spans[-1][1]))
        self._drop(len(self._buffer))
        return pieces

    def _next_piece(self) -> Optional[Piece]:
        length = len(self._buffer)
        if not length:
            return None
        spans = self._detect(self._buffer)
        if not spans:
            self._drop(max(0, length - self._keep))
            return None

        start = spans[0][0]
        finished = [end for _, end in spans if end < length and end - start <= self._max]
        if finished:
            end = finished[-1]
            next_start = next((s for s, _ in spans if s >= end), length)
            if end - start >= self._min or next_start - end >= self._long_pause:
                return self._take(start, end)

        if length - start >= self._max:
            end = finished[-1] if finished else self._quietest_point(start)
            return self._take(start, end)
        return None

    def _quietest_point(self, start: int) -> int:
        """Quietest 100 ms near the length limit, for speech without a pause."""
        frame = SAMPLE_RATE // 10
        end = start + self._max
        first = max(start + self._max // 2, end - int(self.CUT_SEARCH_SECONDS * SAMPLE_RATE))
        count = (end - first) // frame
        if count < 1:
            return end
        frames = self._buffer[first : first + count * frame].reshape(count, frame)
        quietest = int(np.argmin(np.mean(frames ** 2, axis=1)))
        return first + quietest * frame + frame // 2

    def _take(self, start: int, end: int) -> Piece:
        piece = (self._offset + start, self._buffer[start:end].copy())
        self._drop(end)
        return piece

    def _drop(self, count: int):
        self._buffer = self._buffer[count:]
        self._offset += count
