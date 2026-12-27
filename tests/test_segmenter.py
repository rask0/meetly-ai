import numpy as np

from meetly.segmenter import SAMPLE_RATE, Segmenter

FRAME = SAMPLE_RATE // 100


def speech(seconds):
    return np.full(int(seconds * SAMPLE_RATE), 0.5, dtype=np.float32)


def silence(seconds):
    return np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)


def loudness_detector(min_silence=0.5):
    """Stand-in for Silero: anything louder than zero is speech."""
    gap = int(min_silence * SAMPLE_RATE)

    def detect(audio):
        loud = np.flatnonzero(audio)
        if not len(loud):
            return []
        breaks = np.flatnonzero(np.diff(loud) > gap)
        starts = [loud[0], *loud[breaks + 1]]
        ends = [*(loud[breaks] + 1), loud[-1] + 1]
        if len(audio) - ends[-1] < gap:
            ends[-1] = len(audio)
        return [(int(s), int(e)) for s, e in zip(starts, ends)]

    return detect


def run(audio, minimum=4.0, maximum=20.0):
    seg = Segmenter(loudness_detector(), minimum, maximum)
    pieces = []
    for i in range(0, len(audio), SAMPLE_RATE // 10):
        pieces += seg.add(audio[i : i + SAMPLE_RATE // 10])
    return pieces, seg.finish()


def seconds(pieces):
    return [(s / SAMPLE_RATE, (s + len(a)) / SAMPLE_RATE) for s, a in pieces]


def test_cuts_at_pause_with_exact_position():
    live, rest = run(np.concatenate([silence(3), speech(5), silence(1), speech(5), silence(3)]))
    assert seconds(live) == [(3.0, 8.0), (9.0, 14.0)]
    assert rest == []


def test_joins_short_sentences():
    live, _ = run(np.concatenate([speech(2), silence(0.7), speech(3), silence(2)]))
    assert seconds(live) == [(0.0, 5.7)]


def test_releases_a_short_answer_after_a_long_pause():
    live, _ = run(np.concatenate([speech(1), silence(2.1)]))
    assert seconds(live) == [(0.0, 1.0)]


def test_finish_returns_the_unfinished_ending():
    live, rest = run(np.concatenate([speech(5), silence(1), speech(3)]))
    assert seconds(live) == [(0.0, 5.0)]
    assert seconds(rest) == [(6.0, 9.0)]


def test_silence_produces_nothing():
    assert run(silence(60)) == ([], [])


def test_nonstop_speech_is_cut_at_a_quiet_spot_without_loss_or_repeats():
    audio = speech(50)
    quiet = int(17.0 * SAMPLE_RATE)
    audio[quiet : quiet + SAMPLE_RATE // 5] = 0.01
    live, rest = run(audio)
    pieces = live + rest
    assert 17.0 <= len(pieces[0][1]) / SAMPLE_RATE <= 17.2
    assert all(len(a) <= 20 * SAMPLE_RATE for _, a in pieces)
    assert pieces[0][0] == 0
    for (start, a), (following, _) in zip(pieces, pieces[1:]):
        assert start + len(a) == following
    np.testing.assert_array_equal(np.concatenate([a for _, a in pieces]), audio)
