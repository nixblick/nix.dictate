"""QWERTZ typing plan and saved takes (needs the app's venv; no display needed for these parts)."""
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def screen(segments, dead=True):
    """What a German QWERTZ layout shows for the planned ydotool calls."""
    import core
    back = {us: de for de, us in core._DE_FROM_US.items()}
    keys = {tuple(core._key_events(v, dead and k in core._DE_DEAD)): k for k, v in core._DE_KEYS.items()}
    out = []
    for kind, payload in segments:
        out.append("".join(back.get(c, c) for c in payload) if kind == "type" else keys[tuple(payload)])
    return "".join(out)


class Qwertz(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import core  # noqa: F401  (pynput needs a display on Linux)
        except Exception as e:  # pragma: no cover
            raise unittest.SkipTest(f"core not importable here: {e}")

    def plan(self, s):
        import core
        return core.to_ydotool_de(s)

    def test_umlauts_and_punctuation(self):
        for s in ["Müller fährt über die Straße, oder? ÄÖÜ yz YZ", "3+4*5=23 (ok) #1 a/b: x; c_d & e-f §2 °C"]:
            seg, dropped = self.plan(s)
            self.assertEqual((screen(seg), dropped), (s, 0))

    def test_altgr_characters_are_typed_not_dropped(self):
        s = "max@example.de a<b> | 5 € [x] {y} \\ ~ 2² µ ^"
        seg, dropped = self.plan(s)
        self.assertEqual((screen(seg), dropped), (s, 0))

    def test_dead_keys_get_a_space_only_on_standard_layout(self):
        import core
        seg, _ = core.to_ydotool_de("^~", dead_keys=True)
        self.assertTrue(all(p[-2:] == ["57:1", "57:0"] for _, p in seg))
        seg, _ = core.to_ydotool_de("^~", dead_keys=False)
        self.assertEqual(screen(seg, dead=False), "^~")
        self.assertFalse(any("57:1" in p for _, p in seg))

    def test_decomposed_umlauts(self):
        import unicodedata
        s = unicodedata.normalize("NFD", "Grüße Äpfel")
        seg, dropped = self.plan(s)
        self.assertEqual((screen(seg), dropped), ("Grüße Äpfel", 0))

    def test_foreign_script_counted_not_logged(self):
        import core
        from unittest import mock
        done = core.subprocess.CompletedProcess([], 0)
        with mock.patch.object(core, "notify") as note, \
                mock.patch.object(core.subprocess, "run", return_value=done) as run, \
                self.assertLogs("dictate", "WARNING") as cm:
            rc = core._ydotool_type_de("ok Привет")
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_count, 1)  # nothing typed for the dropped part
        note.assert_called_once()
        self.assertIn("6 characters", "".join(cm.output))
        self.assertNotIn("Привет", "".join(cm.output))


class CapsLock(unittest.TestCase):
    def setUp(self):
        import core
        from unittest import mock
        p = mock.patch.object(core, "screen_locked", return_value=False)  # its loginctl call is not typing
        p.start()
        self.addCleanup(p.stop)

    def _typed(self, caps):
        import core
        from unittest import mock
        done = core.subprocess.CompletedProcess([], 0)
        with mock.patch.object(core, "caps_lock_on", return_value=caps), \
                mock.patch.object(core, "_xkb_layout", return_value="us"), \
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}), \
                mock.patch.object(core.subprocess, "run", return_value=done) as run:
            core.type_text("Rückmeldung")
        return [c.args[0] for c in run.call_args_list]

    def test_caps_lock_is_switched_off_around_the_text(self):
        calls = self._typed(True)
        caps = ["ydotool", "key", "58:1", "58:0"]
        self.assertEqual(calls[0], caps)
        self.assertEqual(calls[-1], caps)
        self.assertEqual(calls[1][:2], ["ydotool", "type"])

    def test_wait_before_each_bit_caps_and_layout_once(self):
        import core
        from unittest import mock
        done = core.subprocess.CompletedProcess([], 0)
        order = []
        with mock.patch.object(core, "caps_lock_on", return_value=False) as caps, \
                mock.patch.object(core, "_xkb_layout", return_value="us") as layout, \
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}), \
                mock.patch.object(core.subprocess, "run",
                                  side_effect=lambda cmd, **k: order.append(cmd[-1]) or done):
            core.type_text("eins zwei drei vier fünf sechs", wait=lambda: order.append("wait") or True)
        self.assertEqual(order, ["wait", "eins zwei drei vier", "wait", " fünf sechs"])
        self.assertEqual((caps.call_count, layout.call_count), (1, 1))

    def test_wait_saying_no_stops_typing(self):
        import core
        from unittest import mock
        done = core.subprocess.CompletedProcess([], 0)
        answers = iter([True, False])
        with mock.patch.object(core, "caps_lock_on", return_value=None), \
                mock.patch.object(core, "_xkb_layout", return_value="us"), \
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}), \
                mock.patch.object(core.subprocess, "run", return_value=done) as run:
            core.type_text("eins zwei drei vier fünf", wait=lambda: next(answers))
        self.assertEqual([c.args[0][-1] for c in run.call_args_list], ["eins zwei drei vier"])

    def test_split_words_keeps_the_text(self):
        import core
        for text in ("", " ", "eins", " eins zwei  drei\nvier fünf ", "a b c d e f g h i"):
            self.assertEqual("".join(core.split_words(text, 2)), text)

    def test_no_caps_key_when_off_or_unknown(self):
        for state in (False, None):
            calls = self._typed(state)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][:2], ["ydotool", "type"])


class SavedTakes(unittest.TestCase):
    def test_parallel_takes_keep_all_files_private(self):
        import core
        with tempfile.TemporaryDirectory() as d:
            cfg = {"save_recordings": True, "recordings_dir": d, "recordings_format": "wav"}
            audio = (np.sin(np.arange(1600) / 5) * 8000).astype(np.int16)
            paths = []
            ts = [threading.Thread(target=lambda: paths.append(core.save_recording(audio, cfg))) for _ in range(40)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(len(set(paths)), 40)
            self.assertTrue(all(p and p.exists() for p in paths))
            self.assertEqual(stat.S_IMODE(paths[0].stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(paths[0].parent.stat().st_mode), 0o700)


class Headless(unittest.TestCase):
    def test_transcribe_file_imports_without_display(self):
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        r = subprocess.run([sys.executable, "-c", "import transcribe_file"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])


if __name__ == "__main__":
    unittest.main()


class StartupPin(unittest.TestCase):
    def setUp(self):
        global core
        import core
    """The full-scale block some inputs give right after the stream starts is silenced."""

    def test_pinned_start_is_zeroed_speech_kept(self):
        speech = (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16)
        pin = np.full(8000, -32768, dtype=np.int16)
        pin[0] = -25156  # as recorded: one sample on the way up, then pinned
        audio = np.concatenate([pin, speech]).reshape(-1, 1)
        out = core.strip_startup_pin(audio)
        self.assertEqual(out.shape, audio.shape)
        self.assertEqual(int(np.abs(out[:8000].astype(np.int32)).max()), 0)
        self.assertTrue(np.array_equal(out[8000:, 0], speech))

    def test_clipping_speech_later_is_left_alone(self):
        speech = (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16)
        speech[9000:9100] = 32767
        out = core.strip_startup_pin(speech.copy().reshape(-1, 1))
        self.assertTrue(np.array_equal(out[:, 0], speech))

    def test_take_that_is_all_pin_becomes_silence(self):
        audio = np.full((4579, 1), 32767, dtype=np.int16)
        self.assertEqual(int(np.abs(core.strip_startup_pin(audio)).max()), 0)


WPCTL = """PipeWire 'pipewire-0' [1.4.9, anhi@host, cookie:1]
 └─ Clients:
        33. pipewire                            [1.4.9, anhi@host, pid:2105]

Audio
 ├─ Devices:
 │      48. WD19 Dock                           [alsa]
 │  
 ├─ Sinks:
 │  *   60. Internes Audio Analoges Stereo      [vol: 0.40]
 │  
 ├─ Sources:
 │      58. {a:<35} [vol: 1.00]
 │  *   59. {b:<35} [vol: 0.75]
 │  
 ├─ Filters:
 │  
 └─ Streams:

Video
 ├─ Sources:
 │  *   72. Integrated_Webcam_FHD (V4L2)
"""


class Microphones(unittest.TestCase):
    def setUp(self):
        global core
        import core

    def _run(self, cmd, **kw):
        names = "-n" in cmd
        a = "alsa_input.usb-dock-mic" if names else "USB Audio Headset-Mic"
        b = "alsa_input.pci-analog-stereo" if names else "Internes Audio Analoges Stereo"
        return subprocess.CompletedProcess(cmd, 0, WPCTL.format(a=a, b=b), "")

    def test_lists_audio_sources_only_with_node_names(self):
        from unittest import mock
        with mock.patch.object(core, "IS_LINUX", True), mock.patch.object(core.subprocess, "run", self._run):
            got = core.list_inputs()
        self.assertEqual(got, [("USB Audio Headset-Mic", "alsa_input.usb-dock-mic"),
                               ("Internes Audio Analoges Stereo", "alsa_input.pci-analog-stereo")])

    def test_target_sets_and_clears_the_pipewire_node(self):
        from unittest import mock
        with mock.patch.object(core, "IS_LINUX", True), mock.patch.dict(os.environ, {}, clear=False):
            self.assertIsNone(core._input_target("alsa_input.usb-dock-mic"))
            self.assertEqual(os.environ["PIPEWIRE_NODE"], "alsa_input.usb-dock-mic")
            core._input_target("")
            self.assertNotIn("PIPEWIRE_NODE", os.environ)


class MicWakeUp(unittest.TestCase):
    """The recorder knows when the input delivers real sound (silence and startup pin do not count)."""

    def setUp(self):
        global core
        import core

    def test_ready_only_after_real_sound(self):
        from unittest import mock
        got = {}

        class Stream:
            def __init__(self, **kw):
                got["cb"] = kw["callback"]

            def start(self):
                pass

        r = core.Recorder()
        with mock.patch.object(core.sd, "InputStream", Stream):
            r.start()
        cb = got["cb"]
        cb(np.zeros((512, 1), dtype=np.int16), 512, None, None)
        self.assertIsNone(r.ready_after())
        cb(np.full((512, 1), -32768, dtype=np.int16), 512, None, None)
        self.assertIsNone(r.ready_after())
        self.assertEqual(r.level(), 0)
        cb((np.random.default_rng(1).normal(0, 300, (512, 1))).astype(np.int16), 512, None, None)
        self.assertIsNotNone(r.ready_after())
        self.assertGreater(r.level(), 0)

    def test_tones_are_short_and_soft(self):
        for kind in ("start", "stop", "sent"):
            t = core._tone(core.TONES[kind])
            self.assertLess(len(t) / core.TONE_RATE, 0.25)
            self.assertLessEqual(float(np.abs(t).max()), 0.2)
            self.assertLess(abs(float(t[0])), 0.01)  # faded in: no click


class ScreenLock(unittest.TestCase):
    """A locked screen must never get the text typed into its password field."""

    @classmethod
    def setUpClass(cls):
        try:
            import core  # noqa: F401
        except Exception as e:  # pragma: no cover
            raise unittest.SkipTest(f"core not importable here: {e}")

    def test_locked_hint_is_read(self):
        import core
        from unittest import mock
        for out, want in (("yes\n", True), ("no\n", False)):
            with mock.patch.object(core, "IS_LINUX", True), \
                 mock.patch.object(core.subprocess, "run",
                                   return_value=subprocess.CompletedProcess([], 0, stdout=out)):
                self.assertIs(core.screen_locked(), want)

    def test_no_loginctl_means_not_locked(self):
        import core
        from unittest import mock
        with mock.patch.object(core, "IS_LINUX", True), \
             mock.patch.object(core.subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(core.screen_locked())

    def test_nothing_is_typed_while_locked(self):
        import core
        from unittest import mock
        with mock.patch.object(core, "IS_WINDOWS", False), mock.patch.object(core, "IS_MACOS", False), \
             mock.patch.object(core, "screen_locked", return_value=True), \
             mock.patch.object(core, "notify") as note, \
             mock.patch.object(core.subprocess, "run") as run:
            core.type_text("geheim ist das nicht, aber weg waere es")
        run.assert_not_called()
        note.assert_called_once()

    def test_typing_stops_when_the_screen_locks_half_way(self):
        import core
        from unittest import mock
        done = core.subprocess.CompletedProcess([], 0)
        text = " ".join(f"w{i}" for i in range(core.TYPE_CHECK_WORDS * 3))
        with mock.patch.object(core, "screen_locked", side_effect=[False, False, True]), \
             mock.patch.object(core, "caps_lock_on", return_value=False), \
             mock.patch.object(core, "_xkb_layout", return_value="us"), \
             mock.patch.object(core, "notify") as note, \
             mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}), \
             mock.patch.object(core.subprocess, "run", return_value=done) as run:
            core.type_text(text)
        self.assertEqual(run.call_count, 2)  # the third bit is not typed
        note.assert_called_once()

    def test_unreadable_lock_state_is_logged_and_typing_goes_on(self):
        import core
        from unittest import mock
        bad = subprocess.CompletedProcess([], 1, stdout="")
        with mock.patch.object(core, "IS_LINUX", True), mock.patch.object(core, "_lock_unknown_logged", False), \
             mock.patch.object(core.subprocess, "run", return_value=bad), \
             mock.patch.object(core.log, "warning") as warn:
            self.assertFalse(core.screen_locked())
            self.assertFalse(core.screen_locked())
        warn.assert_called_once()
