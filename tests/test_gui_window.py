"""Main window offscreen: status card, recording timer/level, copy, history (no listener, no mic)."""
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import core
            import gui
            from PyQt6.QtWidgets import QApplication
        except Exception as e:  # pragma: no cover
            raise unittest.SkipTest(f"GUI not importable here: {e}")
        cls.core, cls.gui = core, gui
        cfg = dict(core.DEFAULT_CONFIG, provider="parakeet_local", mode="toggle", key="ctrl_r")
        core.load_config = lambda: dict(cfg)
        core.type_text = lambda *a, **k: None
        gui.MainWindow.start_listener = lambda self: None
        gui.MainWindow._preload_local_if_needed = lambda self: None
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import i18n
        i18n.set_language("en")
        self.w = self.gui.MainWindow()

    def tearDown(self):
        self.w.deleteLater()

    def test_ready_hint_names_the_key(self):
        self.assertEqual(self.w.hint_label.text(), "Tap Right Ctrl to start dictating")
        self.assertTrue(self.w.level_bar.isHidden())

    def test_recording_shows_time_and_level_then_hides(self):
        self.w.recorder.level = lambda: 20000
        self.w.set_status("recording", "Recording...")
        self.w._rec_started = time.monotonic() - 65
        self.w._rec_tick()
        self.assertTrue(self.w.hint_label.text().startswith("1:05"))
        self.assertEqual(self.w.level_bar.value(), 100)
        self.assertFalse(self.w.level_bar.isHidden())
        self.w.set_status("ready", "Ready")
        self.assertTrue(self.w.level_bar.isHidden())
        self.assertFalse(self.w._rec_timer.isActive())

    def test_clipping_turns_the_bar_red_and_says_so(self):
        self.w.recorder.level = lambda: 32767
        self.w.set_status("recording", "Recording...")
        self.w._rec_tick()
        self.assertIn(self.gui.CLIP_COLOR, self.w.level_bar.styleSheet())
        self.assertIn("too loud", self.w.hint_label.text())
        # the warning holds for a moment after the peak, then the bar is normal again
        self.w.recorder.level = lambda: 8000
        self.w._clip_until = time.monotonic() - 0.1
        self.w._rec_tick()
        self.assertNotIn(self.gui.CLIP_COLOR, self.w.level_bar.styleSheet())
        self.assertNotIn("too loud", self.w.hint_label.text())
        self.w.set_status("ready", "Ready")

    def test_word_suggestions_add_and_keep(self):
        import shutil
        import tempfile
        import textfix
        import wordlist_candidates as wc
        from PyQt6.QtCore import Qt
        if not shutil.which("aspell") or wc.aspell_unknown(["Haus"], "de") is None:
            self.skipTest("aspell with German dictionary missing")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "take.txt").write_text("Wir schliessen das. Die Wottliste ist gut.", encoding="utf-8")
            old = textfix.WORDLIST_PATH, wc.OK_PATH
            textfix.WORDLIST_PATH, wc.OK_PATH = tmp / "words.tsv", tmp / "words-ok.txt"
            textfix.WORDLIST_PATH.write_text("# right<TAB>heard\n", encoding="utf-8")
            textfix._cache.update(mtime=None, compiled=None)
            try:
                dlg = self.gui.WordCandidatesDialog(self.w, [tmp])
                heard = {dlg._text(r, dlg.COL_HEARD): r for r in range(dlg.table.rowCount())}
                self.assertEqual(dlg._text(heard["schliessen"], dlg.COL_RIGHT), "schließen")
                self.assertEqual(dlg._checked(), [heard["schliessen"]])
                dlg.add_checked()
                self.assertIn("schließen\tschliessen\n", textfix.WORDLIST_PATH.read_text(encoding="utf-8"))
                r = [r for r in range(dlg.table.rowCount()) if dlg._text(r, dlg.COL_HEARD) == "Wottliste"][0]
                dlg.table.item(r, dlg.COL_CHECK).setCheckState(Qt.CheckState.Checked)
                dlg.keep_checked()
                self.assertEqual(wc.OK_PATH.read_text(encoding="utf-8"), "Wottliste\n")
                self.assertEqual(dlg.added, 1)
                dlg.deleteLater()
            finally:
                textfix.WORDLIST_PATH, wc.OK_PATH = old
                textfix._cache.update(mtime=None, compiled=None)

    def test_history_keeps_earlier_takes_and_copies(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        self.assertFalse(self.w.copy_btn.isEnabled())
        for t in ["eins", "zwei", "drei"]:
            self.w.on_transcribed(t)
        self.assertEqual(self.w.last.toPlainText(), "drei")
        items = [self.w.history.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.w.history.count())]
        self.assertEqual(items, ["zwei", "eins"])
        self.w.copy_btn.click()
        self.assertEqual(QApplication.clipboard().text(), "drei")

    def test_history_is_capped(self):
        for i in range(self.gui.HISTORY_SIZE + 5):
            self.w.on_transcribed(f"take {i}")
        self.assertEqual(self.w.history.count(), self.gui.HISTORY_SIZE)

    def _tap(self, at):
        self.w.press_time = at
        self.w.key_held = False
        orig = self.gui.time.monotonic
        self.gui.time.monotonic = lambda: at
        try:
            self.w.on_press()
            self.w.on_release()
        finally:
            self.gui.time.monotonic = orig

    def _fake_takes(self):
        started, stopped = [], []
        self.w.start_recording = lambda: started.append(1) or True
        self.w.stop_and_transcribe = lambda mode=None: stopped.append(self.gui.SendFlag()) or stopped[-1]
        return started, stopped

    def test_double_tap_marks_the_take_for_enter(self):
        started, stopped = self._fake_takes()
        self._tap(100.0)          # start
        self._tap(105.0)          # stop
        self._tap(105.3)          # second tap: Enter, no new take
        self.assertEqual(len(started), 1)
        self.assertTrue(stopped[0].enter)
        self.assertFalse(self.w.recording_active)
        self._tap(108.0)          # a later tap starts the next take
        self.assertEqual(len(started), 2)

    def test_double_tap_at_the_start_keeps_recording(self):
        started, stopped = self._fake_takes()
        self._tap(100.0)          # start
        self._tap(100.3)          # too soon: ignored
        self.assertTrue(self.w.recording_active)
        self.assertEqual(stopped, [])
        self._tap(104.0)          # real stop
        self.assertFalse(self.w.recording_active)
        self.assertEqual(len(stopped), 1)

    def test_slow_second_tap_starts_a_new_take(self):
        started, stopped = self._fake_takes()
        self._tap(100.0)
        self._tap(105.0)
        self._tap(105.9)
        self.assertEqual(len(started), 2)
        self.assertFalse(stopped[0].enter)

    def test_enter_goes_after_the_text_without_trailing_space(self):
        events = []
        core, gui = self.core, self.gui
        old = core.type_text, core.press_enter, gui.ENTER_PAUSE
        core.type_text = lambda text, app="": events.append(("type", text))
        core.press_enter = lambda: events.append(("enter",))
        gui.ENTER_PAUSE = 0
        try:
            flag = gui.SendFlag()
            self.assertFalse(flag.request())          # asked for while still transcribing
            gui.type_take("Hallo", "", flag)
            self.assertEqual(events, [("type", "Hallo"), ("enter",)])
            events.clear()
            gui.type_take("Ohne", "", gui.SendFlag())
            self.assertEqual(events, [("type", "Ohne")])
            late = gui.SendFlag()
            gui.type_take("Kurz", "", late)
            self.assertTrue(late.request())           # text already typed: Enter goes at once
        finally:
            core.type_text, core.press_enter, gui.ENTER_PAUSE = old

    def test_no_trailing_space_when_sent(self):
        typed = []
        old = self.gui.type_take
        self.gui.type_take = lambda text, app, flag: typed.append(text)
        self.gui.threading.Thread = _Inline
        try:
            flag = self.gui.SendFlag()
            flag.request()
            self.w.on_transcribed("Los", "", "", flag)
            self.w.on_transcribed("Weiter", "", "", self.gui.SendFlag())
        finally:
            self.gui.type_take = old
            self.gui.threading.Thread = _Thread
        self.assertEqual(typed, ["Los", "Weiter "])

    def test_closing_with_a_tray_only_hides(self):
        from unittest import mock
        w = self.w
        w.tray = mock.Mock()
        w.show()
        w.close()
        self.assertFalse(w.isVisible())
        w.show()
        w.close()
        self.assertEqual(w.tray.showMessage.call_count, 1)  # the hint comes once
        w.tray = None

    def test_second_start_shows_the_running_window(self):
        from PyQt6.QtWidgets import QApplication
        name = f"nix.dictate-test-{os.getpid()}"
        self.w.hide()
        server = self.gui.listen_for_show(self.w, name)
        try:
            self.assertTrue(self.gui.show_running_instance(name))
            deadline = time.monotonic() + 3
            while not self.w.isVisible() and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)
            self.assertTrue(self.w.isVisible())
        finally:
            server.close()
        self.assertFalse(self.gui.show_running_instance(name + "-none"))

    def test_live_typing_only_when_it_is_safe(self):
        w = self.w
        w.cfg.update(live_typing=True, mode="toggle", provider="parakeet_local", polish_enabled=False)
        self.assertTrue(w._live_on())
        for change in ({"mode": "ptt"}, {"provider": "groq"}, {"polish_enabled": True}, {"live_typing": False}):
            w.cfg.update(live_typing=True, mode="toggle", provider="parakeet_local", polish_enabled=False)
            w.cfg.update(change)
            self.assertFalse(w._live_on(), change)

    def test_live_take_reads_the_recorders_own_list(self):
        # The list is empty right after the start; the live take must hold that very list,
        # not a stand-in, or it never sees the audio the recorder adds.
        frames = []
        old = self.w.recorder.frames
        self.w.recorder.frames = lambda: frames
        try:
            take = self.w._start_live()
            self.assertIs(take.frames, frames)
            take.cancel()
        finally:
            self.w.recorder.frames = old

    def test_live_take_types_the_rest_then_enter_and_shows_the_whole(self):
        import numpy as np
        import live
        gui, core = self.gui, self.core
        typed, events = [], []

        class Stream:
            def stop(self): pass
            def close(self): pass

        old = (core.save_recording, core.save_transcript, core.press_enter, gui.ENTER_PAUSE)
        core.save_recording = lambda audio, cfg: None
        core.save_transcript = lambda *a: None
        core.press_enter = lambda: events.append("enter")
        gui.ENTER_PAUSE = 0
        try:
            for request_enter, expect in ((False, [" und Schluss. "]), (True, [" und Schluss.", "enter"])):
                typed.clear(); events.clear()
                take = live.LiveTake([], lambda audio: "und Schluss.", lambda s, wait: events.append(s), 16000)
                take.pieces = ["Anfang."]
                flag = gui.SendFlag()
                if request_enter:
                    flag.request()
                audio = (np.ones((16000, 1)) * 1000).astype(np.int16)
                self.w._live_worker((Stream(), [audio]), take, flag)
                self.assertEqual(events, expect)
                self.assertEqual(self.w.last.toPlainText(), "Anfang. und Schluss.")
        finally:
            core.save_recording, core.save_transcript, core.press_enter, gui.ENTER_PAUSE = old

    def test_modern_look_and_back_to_classic(self):
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance()
        style_before = app.style().name()
        classic = {k: getattr(self.w, k).styleSheet() for k in ("info_label", "last", "history", "title_label")}
        self.w.cfg["theme"] = "modern"
        self.w.apply_theme()
        try:
            import theme
            self.assertEqual(theme._active, "modern")
            self.assertTrue(app.styleSheet())
            self.assertFalse(self.w.status_dot.isHidden())
            self.assertIn("double tap", self.w.info_label.text())
            # recording: the time sits in its own label, the clipping warning still shows
            self.w.recorder.level = lambda: 32767
            self.w.set_status("recording", "Recording...")
            self.w._rec_started = time.monotonic() - 65
            self.w._rec_tick()
            self.assertEqual(self.w.time_label.text(), "1:05")
            self.assertFalse(self.w.time_label.isHidden())
            self.assertIn("too loud", self.w.hint_label.text())
            self.assertIn(self.gui.CLIP_COLOR, self.w.level_bar.styleSheet())
            self.w.set_status("ready", "Ready")
            self.assertTrue(self.w.time_label.isHidden())
        finally:
            self.w.cfg["theme"] = "classic"
            self.w.apply_theme()
        self.assertEqual(app.style().name(), style_before)
        self.assertEqual(app.styleSheet(), "")
        self.assertTrue(self.w.status_dot.isHidden())
        self.assertNotIn("double tap", self.w.info_label.text())
        self.assertEqual({k: getattr(self.w, k).styleSheet() for k in classic}, classic)
        self.assertEqual(self.w.settings_btn.text(), "Settings")

    def test_tray_icon_has_a_dot_per_state(self):
        icons = {s: self.gui.make_tray_icon(s) for s in ("ready", "recording", "transcribing", "error")}
        self.assertIs(self.gui.make_tray_icon("ready"), icons["ready"])
        keys = {s: i.pixmap(64, 64).toImage() for s, i in icons.items()}
        self.assertNotEqual(keys["ready"], keys["recording"])
        self.assertNotEqual(keys["recording"], keys["transcribing"])


class Tones(unittest.TestCase):
    """Start tone once the microphone delivers sound, stop tone at the stop, both switchable."""

    @classmethod
    def setUpClass(cls):
        Window.setUpClass.__func__(cls)

    def setUp(self):
        import i18n
        i18n.set_language("en")
        self.w = self.gui.MainWindow()
        self.played = []
        self._old = self.core.play_tone
        self.core.play_tone = self.played.append
        self.ready = None
        self.w.recorder.ready_after = lambda: self.ready
        self.w.recorder.level = lambda: 0

    def tearDown(self):
        self.core.play_tone = self._old
        self.w._rec_timer.stop()
        self.w.deleteLater()

    def test_start_tone_waits_for_the_microphone(self):
        self.w.set_status("recording", "Recording...")
        self.w._rec_tick()
        self.assertEqual(self.played, [])
        self.assertIn("wait for the tone", self.w.hint_label.text())
        self.ready = 0.4
        self.w._rec_tick()
        self.w._rec_tick()
        self.assertEqual(self.played, ["start"])
        self.assertNotIn("wait", self.w.hint_label.text())

    def _stop(self):
        self.w.recorder.detach = lambda: None
        self.w._stop_and_transcribe_worker = lambda *a, **k: None
        self.w._stopped_flag = self.w.stop_and_transcribe()
        self.w._stopped_at = 100.0

    def test_toggle_stop_tone_waits_for_a_second_tap(self):
        self._stop()
        self.assertEqual(self.played, [])           # first tap: a second one may follow
        self.assertTrue(self.w._stop_tone.isActive())
        self.w._stop_tone.stop()
        self.w._stop_tone.timeout.emit()           # window over, no second tap
        self.assertEqual(self.played, ["stop"])

    def test_double_tap_plays_the_sent_tone_at_once(self):
        self._stop()
        self.w.press_time = 100.2
        self.assertTrue(self.w._double_tap())
        self.assertEqual(self.played, ["sent"])
        self.assertFalse(self.w._stop_tone.isActive())

    def test_ptt_stop_tone_at_once_and_switch_off(self):
        self.w.cfg["mode"] = "ptt"
        self._stop()
        self.assertEqual(self.played, ["stop"])
        self.w.cfg["sounds"] = False
        self.w.set_status("ready", "Ready")
        self.w.set_status("recording", "Recording...")
        self.ready = 0.4
        self.w._rec_tick()
        self._stop()
        self.assertEqual(self.played, ["stop"])


class HistoryAfterRestart(unittest.TestCase):
    """With takes kept on disk, a restarted window shows today's takes again."""

    @classmethod
    def setUpClass(cls):
        Window.setUpClass.__func__(cls)

    def setUp(self):
        import tempfile
        import i18n
        i18n.set_language("en")
        self.tmp = tempfile.TemporaryDirectory()
        day = Path(self.tmp.name) / time.strftime("%Y-%m-%d")
        day.mkdir()
        for stem, text in [("091500", "first"), ("101200", "second"), ("101230", ""), ("113000", "newest")]:
            (day / f"{stem}.parakeet.txt").write_text(text + "\n", encoding="utf-8")
        old = self.core.load_config
        self.core.load_config = lambda: dict(old(), save_recordings=True, recordings_dir=self.tmp.name)
        try:
            self.w = self.gui.MainWindow()
        finally:
            self.core.load_config = old

    def tearDown(self):
        self.w.deleteLater()
        self.tmp.cleanup()

    def test_todays_takes_come_back(self):
        from PyQt6.QtCore import Qt
        self.assertEqual(self.w.last.toPlainText(), "newest")
        items = [self.w.history.item(i) for i in range(self.w.history.count())]
        self.assertEqual([(i.data(self.gui.HISTORY_TIME_ROLE), i.text()) for i in items],
                         [("10:12", "second"), ("09:15", "first")])
        self.assertEqual(items[0].data(Qt.ItemDataRole.UserRole), "second")
        self.assertTrue(self.w.copy_btn.isEnabled())

    def test_long_take_wraps_instead_of_scrolling_sideways(self):
        from PyQt6.QtCore import Qt
        long = "wort " * 80
        self.w._add_history(long, "12:00")
        it = self.w.history.item(0)
        self.assertTrue(it.text().endswith("…"))
        self.assertLess(len(it.text()), 160)
        self.assertEqual(it.data(Qt.ItemDataRole.UserRole), long)
        self.assertTrue(self.w.history.wordWrap())
        self.assertEqual(self.w.history.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)


import threading as _threading  # noqa: E402
_Thread = _threading.Thread


class _Inline:
    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


if __name__ == "__main__":
    unittest.main()
