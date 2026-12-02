"""Live typing: pieces are cut at speech pauses and typed in order; synthetic audio, no model."""
import re
import sys
import threading
import time
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live  # noqa: E402

SR = 16000
rng = np.random.default_rng(7)


def noise(secs, level):
    return (rng.standard_normal(int(secs * SR)) * level).astype(np.int16)


def speech(secs, level=3000):
    """Loud noise stands in for speech: the cutter only looks at loudness."""
    return noise(secs, level)


def quiet(secs, level=40):
    return noise(secs, level)


class FakeRecognizer:
    """Names each piece by its order, remembers the lengths it was given."""

    def __init__(self):
        self.lengths = []

    def __call__(self, audio):
        self.lengths.append(len(audio) / SR)
        rms = np.sqrt((audio.astype(np.float64) ** 2).mean()) if len(audio) else 0
        return f"piece{len(self.lengths)}" if rms > 200 else ""


def typer(out):
    """Like core.type_text with wait: asks wait() before each word, stops when it says no."""
    def type_piece(text, wait):
        for word in re.findall(r"\s*\S+|\s+$", text):
            if not wait():
                return
            out.append(word)
    return type_piece


def feed(take, audio, block_s=0.1):
    """Append audio to the take block by block, one step per block, like the recorder and the poll."""
    n = int(block_s * SR)
    for i in range(0, len(audio), n):
        take.frames.append(audio[i:i + n].reshape(-1, 1))
        take.step()


def make(**kw):
    typed = []
    rec = FakeRecognizer()
    take = live.LiveTake([], rec, typer(typed), SR, **kw)
    return take, rec, typed


class Cutter(unittest.TestCase):
    def test_no_cut_without_pause(self):
        c = live.PauseCutter(SR)
        self.assertIsNone(c.cut(speech(5)))

    def test_cut_in_the_pause(self):
        c = live.PauseCutter(SR)
        audio = np.concatenate([quiet(0.5), speech(2), quiet(1.0)])
        n = c.cut(audio)
        self.assertIsNotNone(n)
        self.assertTrue(2.5 <= n / SR <= 3.5, n / SR)

    def test_short_speech_waits(self):
        c = live.PauseCutter(SR)
        audio = np.concatenate([quiet(0.5), speech(0.6), quiet(1.0)])
        self.assertIsNone(c.cut(audio))

    def test_short_pause_is_no_cut(self):
        c = live.PauseCutter(SR)
        audio = np.concatenate([speech(2), quiet(0.3), speech(2)])
        self.assertIsNone(c.cut(audio))

    def test_long_speech_is_cut_anyway(self):
        c = live.PauseCutter(SR, max_s=10)
        n = c.cut(speech(11))
        self.assertIsNotNone(n)
        self.assertTrue(6 <= n / SR <= 11)

    def test_quiet_speaker(self):
        # Speech around -45 dBFS (rms ~180) over a quiet room is still told apart from the pauses.
        c = live.PauseCutter(SR)
        audio = np.concatenate([quiet(0.5, 15), speech(2, 180), quiet(1.0, 15)])
        self.assertIsNotNone(c.cut(audio))

    def test_quiet_level_follows_the_take(self):
        # A very quiet start must not make the louder pauses later count as speech.
        c = live.PauseCutter(SR)
        self.assertIsNotNone(c.cut(np.concatenate([quiet(1, 5), speech(2), quiet(1, 5)])))
        later = np.concatenate([quiet(0.2, 400), speech(2, 4000), quiet(1.0, 400)])
        self.assertIsNotNone(c.cut(later))


class Take(unittest.TestCase):
    def test_pieces_typed_in_order_with_spaces(self):
        take, rec, typed = make()
        feed(take, np.concatenate([speech(2), quiet(1), speech(2), quiet(1), speech(1)]))
        self.assertEqual(typed, ["piece1", " piece2"])
        rest = take.finish(np.concatenate([b.reshape(-1) for b in take.frames]))
        self.assertEqual(rest, "piece3")
        self.assertEqual(take.text(rest), "piece1 piece2 piece3")

    def test_rest_is_what_follows_the_last_cut(self):
        take, rec, typed = make()
        audio = np.concatenate([speech(2), quiet(1), speech(1.5)])
        feed(take, audio)
        take.finish(audio)
        self.assertAlmostEqual(sum(rec.lengths), len(audio) / SR, places=3)

    def test_nothing_typed_without_a_pause(self):
        take, rec, typed = make()
        audio = speech(4)
        feed(take, audio)
        self.assertEqual(typed, [])
        self.assertEqual(take.finish(audio), "piece1")

    def test_cancel_types_nothing_more(self):
        take, rec, typed = make()
        feed(take, np.concatenate([speech(2), quiet(1)]))
        take.cancel()
        feed(take, np.concatenate([speech(2), quiet(1)]))
        self.assertEqual(typed, ["piece1"])
        self.assertEqual(take.finish(np.zeros(10, dtype=np.int16)), "")

    def test_cancel_during_recognition_drops_the_piece(self):
        typed = []
        take = None

        def recognize(audio):
            take.cancel()  # the take is thrown away while this piece is being recognised
            return "late"

        take = live.LiveTake([], recognize, typer(typed), SR)
        feed(take, np.concatenate([speech(2), quiet(1)]))
        self.assertEqual(typed, [])

    def test_prepare_sees_the_start_once(self):
        calls = []

        def prepare(audio):
            calls.append(len(audio))
            out = audio.copy()
            out[:SR // 10] = 0
            return out

        take, rec, typed = make(prepare=prepare)
        feed(take, np.concatenate([speech(2), quiet(1), speech(2), quiet(1)]))
        self.assertEqual(len(calls), 1)
        self.assertGreaterEqual(calls[0], live.PREPARE_S * SR)

    def test_waits_for_the_hotkey_to_come_up(self):
        held = threading.Event()
        held.set()
        threading.Timer(0.2, held.clear).start()
        take, rec, typed = make(held=held.is_set)
        feed(take, np.concatenate([speech(2), quiet(1)]))
        self.assertFalse(held.is_set())
        self.assertEqual(typed, ["piece1"])

    def test_never_types_while_the_hotkey_is_down(self):
        # The hotkey (Ctrl) goes down after the first word of a piece and up a moment later.
        state = {"held": False}
        seen = []

        def type_piece(text, wait):
            for word in re.findall(r"\s*\S+|\s+$", text):
                if not wait():
                    return
                seen.append((state["held"], word))
                if len(seen) == 1:
                    state["held"] = True
                    threading.Timer(0.1, lambda: state.update(held=False)).start()

        take = live.LiveTake([], None, type_piece, SR, held=lambda: state["held"])
        text = " eins zwei drei vier fünf "
        t0 = time.monotonic()
        take.type_gated(text)
        self.assertGreaterEqual(time.monotonic() - t0, 0.09)  # it did wait
        self.assertFalse(any(h for h, _ in seen))
        self.assertEqual("".join(s for _, s in seen), text)

    def test_cancel_ends_the_wait_for_the_hotkey(self):
        typed = []
        take = live.LiveTake([], None, typer(typed), SR, held=lambda: True)
        threading.Timer(0.1, take.cancel).start()
        take.type_gated("nie getippt")
        self.assertEqual(typed, [])

    def test_thread_runs_and_stops(self):
        frames = []
        typed = []
        take = live.LiveTake(frames, FakeRecognizer(), typer(typed), SR, poll_s=0.01).start()
        for b in np.split(np.concatenate([speech(2), quiet(1)]), 30):
            frames.append(b.reshape(-1, 1))
        deadline = time.monotonic() + 3
        while not typed and time.monotonic() < deadline:
            time.sleep(0.01)
        take.stop()
        self.assertEqual(typed, ["piece1"])

    def test_failing_piece_leaves_it_to_the_stop(self):
        calls = []

        def recognize(audio):
            calls.append(len(audio))
            if len(calls) == 1:
                raise RuntimeError("model hiccup")
            return "all"

        frames = []
        take = live.LiveTake(frames, recognize, lambda t, w: None, SR, poll_s=0.01)
        audio = np.concatenate([speech(2), quiet(1), speech(1)])
        frames.extend(b.reshape(-1, 1) for b in np.split(audio, 10))
        with self.assertRaises(RuntimeError):
            take.step()
        # The worker thread ends after a failure; the stop recognises the failed piece again.
        rest = take.finish(audio)
        self.assertEqual(rest, "all")
        self.assertEqual(calls[1], len(audio))


class German(unittest.TestCase):
    def test_setting_is_translated(self):
        import i18n
        i18n.set_language("de")
        try:
            self.assertEqual(i18n.tr("Type along while speaking (at each pause)"),
                             "Beim Sprechen mitschreiben (an jeder Pause)")
        finally:
            i18n.set_language("en")


if __name__ == "__main__":
    unittest.main()
