"""Word list candidates: counting, skipping known words, words with digits."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import wordlist_candidates as wc  # noqa: E402


class Candidates(unittest.TestCase):
    def test_unknown_words_ranked_with_example(self):
        texts = ["Red1 Logs gehen. Die Wottliste ist gut.", "Wottliste nochmal, und Repo dazu."]
        unknown = {"Wottliste", "Logs", "Repo"}
        rows = wc.candidates(texts, known={"repo"}, unknown_in=lambda ws: ws & unknown)
        self.assertEqual([(n, w) for n, w, _ in rows], [(2, "Wottliste"), (1, "Logs"), (1, "Red1")])
        self.assertIn("Die Wottliste ist gut", rows[0][2])

    def test_plain_numbers_are_ignored(self):
        rows = wc.candidates(["um 1530 Uhr"], known=set(), unknown_in=lambda ws: set())
        self.assertEqual(rows, [])


class Eszett(unittest.TestCase):
    DE_KNOWS = {"heißt", "Großteil", "Masse", "Maße"}

    def unknown(self, ws):
        return {w for w in ws if w not in self.DE_KNOWS}

    def test_swiss_spelling_gets_the_eszett_form(self):
        fixes = wc.eszett_fixes({"heisst", "Grossteil", "Prozess", "Logs"}, self.unknown)
        self.assertEqual(fixes, {"heisst": "heißt", "Grossteil": "Großteil"})

    def test_paste_lines_prefer_lower_case(self):
        lines = wc.paste_lines({"Heisst": "Heißt", "heisst": "heißt", "Grossteil": "Großteil"})
        self.assertEqual(lines, ["Großteil\tGrossteil", "heißt\theisst"])


if __name__ == "__main__":
    unittest.main()
