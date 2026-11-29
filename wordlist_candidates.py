#!/usr/bin/env python3
"""Suggest word list entries from your own transcripts.

Reads the saved transcripts (*.parakeet.txt and other *.txt next to recordings), applies the
current word list, and lists the words that neither the German nor the English dictionary knows,
most frequent first, each with one short example. Words in Swiss spelling ("heisst",
"Grossteil") get their ß form and a ready line for words.tsv. Those are the names and terms the model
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


def eszett_fixes(words, unknown_in):
    """{word: right} for words written with "ss" where the dictionary only knows the ß form
    ("heisst" -> "heißt", "Grossteil" -> "Großteil"). The recognizer often writes Swiss
    spelling. unknown_in: function(set_of_words) -> the ones the German dictionary rejects."""
    tries = {}
    for w in words:
        if "ss" not in w:
            continue
        i = w.find("ss")
        while i != -1:
            tries.setdefault(w, []).append(w[:i] + "ß" + w[i + 2:])
            i = w.find("ss", i + 1)
    if not tries:
        return {}
    unknown = unknown_in({v for vs in tries.values() for v in vs})
    fixes = {}
    for w, vs in tries.items():
        good = [v for v in vs if v not in unknown]
        if len(good) == 1:  # two possible spots and both fine: let a human decide
            fixes[w] = good[0]
    return fixes


def paste_lines(fixes):
    """words.tsv lines, one per word ignoring case; the lower-case form wins, since the
    word list keeps a capital at a sentence start by itself."""
    by_key = {}
    for w, right in sorted(fixes.items(), key=lambda kv: kv[0].lower() != kv[0]):
        by_key.setdefault(w.lower(), (w, right))
    return [f"{right}\t{w}" for w, right in sorted(by_key.values(), key=lambda p: p[1].lower())]


def scan(targets=None, min_count=1):
    """Read the transcripts and return (number of files, rows, ß fixes).

    rows: [(count, word, example)] most frequent first. Raises RuntimeError with a message
    for a human when there are no transcripts or aspell (German) is missing."""
    files = list(transcripts(targets or [recordings_dir()]))
    if not files:
        raise RuntimeError("no transcripts found")
    texts = [textfix.apply_wordlist(f.read_text(encoding="utf-8", errors="replace")) for f in files]
    if aspell_unknown(["Haus"], "de") is None:
        raise RuntimeError("aspell with a German dictionary is missing (install aspell-de, aspell-en)")

    def unknown_in(words):
        if not words:
            return set()
        de_unknown = aspell_unknown(sorted(words), "de") or set()
        en_unknown = aspell_unknown(sorted(de_unknown), "en")
        return de_unknown if en_unknown is None else de_unknown & en_unknown

    rows = [r for r in candidates(texts, known_words(), unknown_in) if r[0] >= min_count]
    fixes = eszett_fixes({w for _, w, _ in rows}, lambda ws: aspell_unknown(sorted(ws), "de") or set())
    return len(files), rows, fixes


def add_rules(pairs):
    """Append (right, heard) pairs to words.tsv, one line each. Returns how many."""
    pairs = [(r.strip(), h.strip()) for r, h in pairs if r.strip() and h.strip() and r.strip() != h.strip()]
    if not pairs:
        return 0
    path = textfix.ensure_wordlist()
    text = path.read_text(encoding="utf-8-sig")
    with open(path, "a", encoding="utf-8") as fh:
        if text and not text.endswith("\n"):
            fh.write("\n")
        fh.writelines(f"{r}\t{h}\n" for r, h in pairs)
    return len(pairs)


def mark_ok(words):
    """Never suggest these words again (words-ok.txt)."""
    words = [w.strip() for w in words if w.strip()]
    if words:
        paths.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(OK_PATH, "a", encoding="utf-8") as fh:
            fh.writelines(w + "\n" for w in words)
    return len(words)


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
        print(f"{mark_ok(a.ok)} added to {OK_PATH}")
        return 0

    try:
        nfiles, rows, fixes = scan(a.targets, a.min)
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1 if "transcripts" in str(e) else 2
    shown = rows if a.top == 0 else rows[: a.top]
    print(f"{nfiles} transcripts, {len(rows)} unknown words" + (f", top {len(shown)}" if len(shown) < len(rows) else ""))
    width = max((len(fixes[w]) + 4 for _, w, _ in shown if w in fixes), default=0)
    for n, w, ex in shown:
        hint = f"-> {fixes[w]} " if w in fixes else ""
        print(f"{n:4}  {w:<22} {hint:<{width}}{ex}")
    if fixes:
        print(f"\n{len(fixes)} words in Swiss spelling (ss for ß); ready for words.tsv:")
        for line in paste_lines(fixes):
            print("  " + line.replace("\t", "<TAB>"))
    if rows:
        print(f"\nAdd mishearings to {textfix.WORDLIST_PATH} as  right<TAB>{shown[0][1]}")
        print(f"Keep correct words quiet with:  {Path(sys.argv[0]).name} --ok WORD ...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
