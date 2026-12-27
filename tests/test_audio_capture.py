import numpy as np
import pytest

from meetly.audio_capture import Resampler


def tone(hz, rate, seconds=1.0):
    return np.sin(2 * np.pi * hz * np.arange(int(rate * seconds)) / rate).astype(np.float32)


def convert(audio, rate, block):
    resampler = Resampler(rate)
    return np.concatenate([resampler.process(audio[i : i + block]) for i in range(0, len(audio), block)])


def level(audio):
    return float(np.sqrt(np.mean(audio[1000:-1000] ** 2)))


@pytest.mark.parametrize("rate", [44100, 48000])
def test_keeps_speech_and_removes_what_does_not_fit(rate):
    block = rate // 10
    assert level(convert(tone(1000, rate), rate, block)) == pytest.approx(0.707, abs=0.02)
    assert level(convert(tone(12000, rate), rate, block)) < 0.01


@pytest.mark.parametrize("rate", [44100, 48000])
def test_blocks_join_without_seams_and_keep_the_length(rate):
    audio = tone(440, rate, 10)
    blocks = convert(audio, rate, rate // 10)
    assert len(blocks) == pytest.approx(160_000, abs=2)
    np.testing.assert_allclose(blocks, convert(audio, rate, len(audio)), atol=1e-4)
