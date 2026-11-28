#!/usr/bin/env python3
"""Suggest word list entries from your own transcripts.

Reads the saved transcripts (*.parakeet.txt and other *.txt next to recordings), applies the
current word list, and lists the words that neither the German nor the English dictionary knows,
most frequent first, each with one short example. Those are the names and terms the model
mishears for you; add the good ones to words.tsv (tray menu "Edit word list").

Words you have checked and want to keep as they are go into words-ok.txt in the config folder
(one per line, or `--ok WORD ...`); they are not suggested again.

Spell checking uses `aspell` (packages aspell-de, aspell-en); no Python dependency.
Runs headless; nothing leaves the machine.

  wordlist_candidates.py                 # all transcripts in the recordings folder
  wordlist_candidates.py ~/interviews    # other folders or files
  wordlist_candidates.py --min 2         # only words seen at least twice
  wordlist_candidates.py --ok Häuser LST # never suggest these again
"""
import argparse
import json
import re
import shutil
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path

import paths
import textfix

OK_PATH = paths.CONFIG_DIR / "words-ok.txt"
# Letters (incl. umlauts) and digits, inner hyphens/dots kept: "Red1", "bretteins-App", "nix.dictate"
TOKEN = re.compile(r"[^\W_](?:[\w.\-]*[^\W_])?")


def recordings_dir():
    """recordings_dir from config.json (only that key is used), else the default."""
    try:
        cfg = json.loads(paths.CONFIG_PATH.read_text(encoding="utf-8"))
        if cfg.get("recordings_dir"):
            return Path(cfg["recordings_dir"]).expanduser()
    except (OSError, ValueError):
        pass
    return paths.RECORDINGS_DIR


def transcripts(targets):
    for t in targets:
        t = Path(t).expanduser()
        if t.is_file():
            yield t
        elif t.is_dir():
            yield from sorted(p for p in t.rglob("*.txt") if not p.name.endswith(".part"))


def known_words():
    """Words that are fine as they are: right spellings from words.tsv plus words-ok.txt."""
    ok = set()
    try:
        for line in textfix.WORDLIST_PATH.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.startswith("#") and "\t" in line:
                ok.update(w.lower() for w in TOKEN.findall(line.split("\t", 1)[0]))
    except OSError:
        pass
    try:
        ok.update(w.strip().lower() for w in OK_PATH.read_text(encoding="utf-8").splitlines() if w.strip())
    except OSError:
        pass
    return ok


def aspell_unknown(words, lang):
    """Subset of words aspell does not know in `lang`; None if aspell or the dictionary is missing."""
    if not shutil.which("aspell"):
        return None
    r = subprocess.run(["aspell", "-l", lang, "--encoding=utf-8", "list"],
                       input="\n".join(words), capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return set(r.stdout.split())


def candidates(texts, known, unknown_in):
    """[(count, word, example)] for words no dictionary knows, most frequent first.

    texts: iterable of transcript strings (word list already applied)
    known: lower-case words to skip
    unknown_in: function(set_of_words) -> set of words no dictionary knows
    """
    counts, example = Counter(), {}
    for text in texts:
        for m in TOKEN.finditer(text):
            w = m.group(0)
            if w.isdigit() or w.lower() in known:
                continue
            counts[w] += 1
            if w not in example:
                a, b = max(0, m.start() - 30), min(len(text), m.end() + 30)
                example[w] = ("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")
    # A word with digits ("Red1") is always a candidate: the dictionary would only see its letters.
    with_digits = {w for w in counts if any(c.isdigit() for c in w)}
    unknown = unknown_in(set(counts) - with_digits) | with_digits
    rows = [(n, w, example[w]) for w, n in counts.items() if w in unknown]
    return sorted(rows, key=lambda r: (-r[0], r[1].lower()))


def main():
    if hasattr(signal, "SIGPIPE"):  # `... | head` ends quietly instead of a traceback
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("targets", nargs="*", help="folders or files (default: recordings folder)")
    ap.add_argument("--min", type=int, default=1, help="only words seen at least this often")
    ap.add_argument("--top", type=int, default=40, help="show at most this many (0 = all)")
    ap.add_argument("--ok", nargs="+", metavar="WORD", help="add words to words-ok.txt and exit")
    a = ap.parse_args()

    if a.ok:
        paths.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(OK_PATH, "a", encoding="utf-8") as fh:
            fh.writelines(w + "\n" for w in a.ok)
        print(f"{len(a.ok)} added to {OK_PATH}")
        return 0

    files = list(transcripts(a.targets or [recordings_dir()]))
    if not files:
        print("no transcripts found", file=sys.stderr)
        return 1
    texts = [textfix.apply_wordlist(f.read_text(encoding="utf-8", errors="replace")) for f in files]

    de = aspell_unknown(["Haus"], "de")
    if de is None:
        print("aspell with a German dictionary is missing (install aspell-de, aspell-en)", file=sys.stderr)
        return 2

    def unknown_in(words):
        if not words:
            return set()
        de_unknown = aspell_unknown(sorted(words), "de") or set()
        en_unknown = aspell_unknown(sorted(de_unknown), "en")
        return de_unknown if en_unknown is None else de_unknown & en_unknown

    rows = [r for r in candidates(texts, known_words(), unknown_in) if r[0] >= a.min]
    shown = rows if a.top == 0 else rows[: a.top]
    print(f"{len(files)} transcripts, {len(rows)} unknown words" + (f", top {len(shown)}" if len(shown) < len(rows) else ""))
    for n, w, ex in shown:
        print(f"{n:4}  {w:<22} {ex}")
    if rows:
        print(f"\nAdd mishearings to {textfix.WORDLIST_PATH} as  right<TAB>{shown[0][1]}")
        print(f"Keep correct words quiet with:  {Path(sys.argv[0]).name} --ok WORD ...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
