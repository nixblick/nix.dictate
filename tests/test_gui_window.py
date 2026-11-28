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
