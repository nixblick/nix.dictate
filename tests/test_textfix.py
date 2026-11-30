"""Word list: python -m unittest discover -s tests (from the repo root)."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import textfix  # noqa: E402

RULES = """﻿# comment line
.gitignore\tGitIg|git Ignore|Gitignore
nix.dictate\tNix Dictate|Nix
bretteins\tPred 1|Pread 1
bretteins-App\tPred 1 App|Brett eins App
ABC\tx y z w
LONG\txyzw App
Claude Code\tCloud Code
nixblick Analytics\tNixblick Analytics|Nix Blick Analytics
hinjas\tHinyas|Hinjas
heißt\theisst
"""


class WordList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "words.tsv"
        self.path.write_text(RULES, encoding="utf-8")
        self._old = textfix.WORDLIST_PATH
        textfix.WORDLIST_PATH = self.path
        textfix._cache.update(mtime=None, compiled=None)

    def tearDown(self):
        textfix.WORDLIST_PATH = self._old
        textfix._cache.update(mtime=None, compiled=None)
        self.tmp.cleanup()

    def fix(self, s):
        return textfix.apply_wordlist(s)

    def test_lowercase_right_keeps_capital_at_sentence_start(self):
        self.assertEqual(self.fix("Heisst das, es heisst so? Heisst es."), "Heißt das, es heißt so? Heißt es.")
        self.assertEqual(self.fix("[00:00:05] André: Heisst"), "[00:00:05] André: Heißt")
        self.assertEqual(self.fix("es Heisst"), "es heißt")  # mid-sentence: the rule's spelling

    def test_basic_and_hyphens(self):
        self.assertEqual(self.fix("er testet die Pread-1-App"), "er testet die bretteins-App")
        self.assertEqual(self.fix("um PRED 1 zu testen"), "um bretteins zu testen")
        self.assertEqual(self.fix("und Cloud Code hilft"), "und Claude Code hilft")

    def test_comma_or_period_between_parts(self):
        self.assertEqual(self.fix("das ist Cloud, Code"), "das ist Claude Code")
        self.assertEqual(self.fix("mit Cloud. Code"), "mit Claude Code")
        self.assertEqual(self.fix("ein Cloud,, Code"), "ein Cloud,, Code")  # one mark at most
        self.assertEqual(self.fix("die Cloud. Dann Code"), "die Cloud. Dann Code")  # other words between

    def test_already_right_suffix_and_prefix(self):
        self.assertEqual(self.fix("steht in der .gitignore drin"), "steht in der .gitignore drin")
        self.assertEqual(self.fix("ich nutze nix.dictate gern"), "ich nutze nix.dictate gern")
        self.assertEqual(self.fix("per GitIg und git Ignore"), "per .gitignore und .gitignore")

    def test_case_only_fixes(self):
        self.assertEqual(self.fix("das sind Nixblick Analytics mit"), "das sind nixblick Analytics mit")
        self.assertEqual(self.fix("Hinjas und Hinyas"), "hinjas und hinjas")
        self.assertEqual(self.fix("in der .Gitignore"), "in der .gitignore")
        self.assertEqual(self.fix("mit Nix.dictate"), "mit nix.dictate")  # only the matched part is touched

    def test_longest_variant_by_letters(self):
        self.assertEqual(self.fix("xyzw App"), "LONG")

    def test_whole_words_only(self):
        self.assertEqual(self.fix("Predigt 1 und Bredow"), "Predigt 1 und Bredow")
        self.assertEqual(self.fix("Am Brett 1 spielt er"), "Am Brett 1 spielt er")

    def test_bom_not_typed(self):
        self.assertNotIn("﻿", self.fix("GitIg"))

    def test_bad_encoding_ignored_once(self):
        self.path.write_bytes("Ä\tae\n".encode("utf-16"))
        os.utime(self.path, (time.time() + 5, time.time() + 5))
        with self.assertLogs("dictate", "WARNING") as cm:
            self.assertEqual(self.fix("ae"), "ae")
            self.assertEqual(self.fix("ae"), "ae")
        self.assertEqual(len(cm.output), 1)


if __name__ == "__main__":
    unittest.main()
