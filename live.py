"""Live typing: transcribe a take piece by piece at speech pauses while it is still recording.

The whole-take flow waits for the stop and then recognises everything at once. In live mode a
worker watches the growing take; when the speaker pauses, the audio up to the pause is
recognised and typed right away, and the rest follows at the stop. What is typed stays typed,
so a piece is only cut at a real pause and only once it holds enough speech to be recognised
well.

No Qt in here: the GUI hands in callables for recognising and typing.
"""
import threading
import time

import numpy as np

WIN_S = 0.03          # analysis window
PAUSE_S = 0.7         # this much quiet after speech ends a piece
MIN_SPEECH_S = 1.5    # a piece needs this much speech, shorter ones wait for the next pause
MAX_PIECE_S = 25.0    # a piece without a pause is cut at its quietest spot after this long
NOISE_FACTOR = 3.0    # speech is this many times louder (RMS) than the quiet parts of the take
MIN_LEVEL = 30.0      # RMS below this is quiet in any case (int16 scale)
PREPARE_S = 1.0       # the start of the take is handed to `prepare` (startup pin) once this long
HIST_W = 100         # windows (3 s) of the pieces before, for a piece still too short


def window_rms(audio, sr, win_s=WIN_S):
    """RMS per window of int16 mono audio (1-D), as float."""
    n = max(1, int(win_s * sr))
    k = len(audio) // n
    if k == 0:
        return np.zeros(0)
    w = audio[:k * n].astype(np.float64).reshape(k, n)
    return np.sqrt((w * w).mean(axis=1))


class PauseCutter:
    """Finds where a piece of speech can be cut. Keeps the quiet level of the take across pieces."""

    def __init__(self, sr, pause_s=PAUSE_S, min_speech_s=MIN_SPEECH_S, max_s=MAX_PIECE_S):
        self.sr = sr
        self.win = max(1, int(WIN_S * sr))
        self.pause_w = max(1, int(round(pause_s / WIN_S)))
        self.min_speech_w = max(1, int(round(min_speech_s / WIN_S)))
        self.max_n = int(max_s * sr)
        self.hist = np.zeros(0)  # window RMS of the pieces already cut, for the quiet level

    def _threshold(self, rms):
        # The quiet level is the low end of the piece being looked at: a pause makes up well over
        # a tenth of it. A piece too short for that borrows the end of the pieces before it.
        # Digital silence at the start (rms 0) says nothing about the room and is left out.
        seen = rms[rms > 0]
        if len(seen) < self.min_speech_w:
            seen = np.concatenate([self.hist, seen])
            seen = seen[seen > 0]
        floor = float(np.percentile(seen, 10)) if len(seen) >= self.pause_w else 0.0
        return max(floor * NOISE_FACTOR, MIN_LEVEL)

    def _cut_at(self, rms, n):
        self.hist = np.concatenate([self.hist, rms[:n // self.win]])[-HIST_W:]
        return n

    def cut(self, audio):
        """Sample index to cut `audio` (the not yet recognised part of the take) at, or None."""
        rms = window_rms(audio, self.sr)
        if len(rms) == 0:
            return None
        speech = rms > self._threshold(rms)
        quiet_run = 0
        seen = 0
        for i, s in enumerate(speech):
            if s:
                seen += 1
                quiet_run = 0
                continue
            quiet_run += 1
            if quiet_run == self.pause_w and seen >= self.min_speech_w:
                # Cut in the middle of the pause: the piece keeps its last syllable's tail,
                # the next piece starts in quiet.
                return self._cut_at(rms, (i + 1 - self.pause_w // 2) * self.win)
        if len(audio) >= self.max_n:
            # No pause for a long time: cut at the quietest spot of the last third. (Speech that
            # never pauses looks quiet to the threshold, so this does not ask for speech.)
            start = len(rms) * 2 // 3
            return self._cut_at(rms, (start + int(rms[start:].argmin())) * self.win + self.win // 2)
        return None


class LiveTake:
    """Recognises and types one take piece by piece while it records.

    frames      the recorder's list of audio blocks, still growing (int16, (n, 1) or (n,))
    recognize   audio -> text (already corrected); runs on the worker thread
    type_piece  (text, wait) -> None; types into the focused window, calling wait() before each
                bit of a few words and stopping when it returns False (core.type_text)
    prepare     audio -> audio for the start of the take (e.g. silence a startup pin)
    held        () -> True while the hotkey is down; typing waits for it to come up

    step() does one round and is what the tests drive; start() runs it on a thread.
    finish(audio) recognises what is left after the stop and returns it; type_gated types it.
    """

    def __init__(self, frames, recognize, type_piece, sr, prepare=None, held=None,
                 poll_s=0.1, cutter=None, log=None):
        self.frames = frames
        self.recognize = recognize
        self.type_piece = type_piece
        self.sr = sr
        self.prepare = prepare
        self.held = held or (lambda: False)
        self.poll_s = poll_s
        self.cutter = cutter or PauseCutter(sr)
        self.log = log
        self.pieces = []       # texts typed so far
        self.consumed = 0      # samples of the take already recognised
        self._seen = 0         # frames already taken from the list
        self._buf = np.zeros(0, dtype=np.int16)
        self._prepared = prepare is None
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._thread = None

    # -------------------------------------------------------------- worker
    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.wait(self.poll_s):
            try:
                self.step()
            except Exception:
                if self.log:
                    self.log.exception("live piece failed, the rest comes at the stop")
                return

    def _take_new(self):
        n = len(self.frames)
        if n > self._seen:
            new = [np.asarray(b).reshape(-1) for b in self.frames[self._seen:n]]
            self._seen = n
            self._buf = np.concatenate([self._buf] + new)
        if not self._prepared and self.consumed + len(self._buf) >= PREPARE_S * self.sr:
            self._buf = self.prepare(self._buf)
            self._prepared = True

    def step(self):
        """Take the new audio; if it holds a finished piece, recognise and type it."""
        if self._cancel.is_set():
            return False
        self._take_new()
        if not self._prepared:
            return False
        cut = self.cutter.cut(self._buf)
        if cut is None:
            return False
        # Counted as done only once recognised: if this fails, the stop takes it up again.
        text = self.recognize(self._buf[:cut])
        self._buf = self._buf[cut:]
        self.consumed += cut
        if text and not self._cancel.is_set():
            self.type_gated((" " if self.pieces else "") + text)
            self.pieces.append(text)
        return True

    def keys_up(self):
        """Wait until the hotkey is let go (or the take is dropped). Returns False if dropped."""
        while self.held() and not self._cancel.is_set():
            time.sleep(0.01)
        return not self._cancel.is_set()

    def type_gated(self, text):
        """Type text so that no key goes out while the hotkey is down: a hotkey such as Ctrl,
        tapped to stop while a piece is being typed, would turn the letters into shortcuts
        (Ctrl+C, Ctrl+D in a terminal). type_piece calls keys_up before each bit of a few words.
        No time limit: a dropped take ends the wait."""
        self.type_piece(text, self.keys_up)

    # -------------------------------------------------------------- end of the take
    def stop(self):
        """Let the worker finish the piece it is on, then end it. Blocks until it has."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def cancel(self):
        """Drop the take: nothing more is typed."""
        self._cancel.set()
        self._stop.set()

    def finish(self, audio):
        """After stop(): recognise the rest of the complete take `audio` (1-D or (n, 1)).
        Returns the rest's text; nothing is typed here."""
        self.stop()
        if self._cancel.is_set():
            return ""
        rest = np.asarray(audio).reshape(-1)[self.consumed:]
        return self.recognize(rest) if len(rest) else ""

    def text(self, rest=""):
        """The whole take as one text."""
        return " ".join(p for p in self.pieces + [rest] if p)
