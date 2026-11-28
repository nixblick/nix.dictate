"""Speaker turns: merging, overlaps, numbering by first appearance, names."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import diarize  # noqa: E402


class Turns(unittest.TestCase):
    def test_numbered_by_first_appearance(self):
        # the clustering calls the first speaker "1" and the second "0": we renumber 1, 2
        t = diarize.turns([(0.0, 4.0, 1), (4.5, 9.0, 0), (9.2, 12.0, 1)])
        self.assertEqual([s for _, _, s in t], [1, 2, 1])

    def test_same_speaker_with_short_gap_is_one_turn(self):
        t = diarize.turns([(0.0, 3.0, 0), (3.5, 6.0, 0), (8.0, 9.0, 0)])
        self.assertEqual(t, [(0.0, 6.0, 1), (8.0, 9.0, 1)])

    def test_overlap_is_cut_not_transcribed_twice(self):
        t = diarize.turns([(0.0, 5.0, 0), (4.0, 8.0, 1)])
        self.assertEqual(t, [(0.0, 5.0, 1), (5.0, 8.0, 2)])

    def test_fully_covered_or_tiny_pieces_are_dropped(self):
        t = diarize.turns([(0.0, 10.0, 0), (2.0, 3.0, 1), (10.0, 10.2, 1), (11.0, 13.0, 1)])
        self.assertEqual(t, [(0.0, 10.0, 1), (11.0, 13.0, 2)])

    def test_names(self):
        self.assertEqual(diarize.speaker_names("Interviewer, André", 3),
                         {1: "Interviewer", 2: "André", 3: "Speaker 3"})
        self.assertEqual(diarize.speaker_names("", 2), {1: "Speaker 1", 2: "Speaker 2"})


if __name__ == "__main__":
    unittest.main()
