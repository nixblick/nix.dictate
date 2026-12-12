import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import local_stt


class FakeRecognizer:
    def __init__(self, num_threads):
        self.num_threads = num_threads
        self.last_use = time.monotonic()


class IdleUnload(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(local_stt, "LocalRecognizer", FakeRecognizer)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.reset)
        self.reset()

    def reset(self):
        local_stt.set_idle_unload(0)
        local_stt._instance = None

    def test_unloads_after_idle_and_loads_again(self):
        local_stt.set_idle_unload(0.1 / 60)
        first = local_stt.get_recognizer(4)
        time.sleep(0.4)
        self.assertIsNone(local_stt._instance)
        self.assertIsNot(local_stt.get_recognizer(4), first)

    def test_use_postpones_the_unload(self):
        local_stt.set_idle_unload(0.4 / 60)
        rec = local_stt.get_recognizer(4)
        for _ in range(6):
            time.sleep(0.1)
            rec.last_use = time.monotonic()
        self.assertIs(local_stt._instance, rec)

    def test_zero_keeps_the_model(self):
        rec = local_stt.get_recognizer(4)
        time.sleep(0.2)
        self.assertIs(local_stt._instance, rec)


if __name__ == "__main__":
    unittest.main()
