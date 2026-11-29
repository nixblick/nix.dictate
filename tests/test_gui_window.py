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


if __name__ == "__main__":
    unittest.main()
