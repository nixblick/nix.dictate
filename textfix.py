"""Personal word list: fix names the recognizer mishears ("Pred 1" -> "bretteins").

words.tsv in the config folder, one rule per line: right<TAB>heard 1|heard 2|...
No GUI or audio imports, so the file transcriber can use it headless.
"""
import logging
import re
import threading
from pathlib import Path

from paths import CONFIG_DIR

log = logging.getLogger("dictate")

WORDLIST_PATH = CONFIG_DIR / "words.tsv"
WORDLIST_EXAMPLE = Path(__file__).resolve().parent / "words.example.tsv"
WORDLIST_WARN_RULES = 1000  # beyond this, every take gets noticeably slower

_lock = threading.Lock()
_cache = {"mtime": None, "compiled": None}


def ensure_wordlist():
    """Return the word list path; on first use create it from words.example.tsv."""
    if not WORDLIST_PATH.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            text = WORDLIST_EXAMPLE.read_text(encoding="utf-8")
        except OSError:
            text = "# right<TAB>heard 1|heard 2\n"
        WORDLIST_PATH.write_text(text, encoding="utf-8")
    return WORDLIST_PATH


def _parse(text):
    """[(pattern, right, letters)] for every variant; letters = its length without separators."""
    rules = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "\t" not in line:
            continue
        right, heard = line.split("\t", 1)
        right = right.strip()
        if not right:
            continue
        for variant in heard.split("|"):
            parts = [p for p in re.split(r"[\s\-]+", variant.strip()) if p]
            if parts:
                pattern = r"[\s\-]*".join(re.escape(p) for p in parts)
                rules.append((pattern, right, sum(len(p) for p in parts)))
    return rules


def _compile(rules):
    if not rules:
        return None
    # Longest variant first (by letters, not by escaped pattern length), so
    # "Brett eins App" wins over "Brett eins".
    rules = sorted(rules, key=lambda r: -r[2])
    alts = "|".join(f"(?P<w{i}>{p})" for i, (p, _, _) in enumerate(rules))
    rx = re.compile(rf"(?<!\w)(?:{alts})(?!\w)", re.IGNORECASE)
    return rx, [r for _, r, _ in rules]


def _load():
    try:
        mtime = WORDLIST_PATH.stat().st_mtime
    except OSError:
        return None
    with _lock:
        if mtime == _cache["mtime"]:
            return _cache["compiled"]
        compiled = None
        try:
            # utf-8-sig: a BOM from Windows Notepad must not end up in the first rule
            rules = _parse(WORDLIST_PATH.read_text(encoding="utf-8-sig"))
            if len(rules) > WORDLIST_WARN_RULES:
                log.warning("word list has %d variants; above %d every take gets slower",
                            len(rules), WORDLIST_WARN_RULES)
            compiled = _compile(rules)
        except (OSError, UnicodeDecodeError, re.error) as e:
            # cached with its mtime, so this is logged once per file version, not per take
            log.warning("word list %s ignored: %s (save it as UTF-8)", WORDLIST_PATH, e.__class__.__name__)
        _cache.update(mtime=mtime, compiled=compiled)
        return compiled


def _already_right(text, start, end, right):
    """True if [start, end) lies inside an occurrence of `right` (case-insensitive),
    e.g. "gitignore" inside ".gitignore" or "nix" inside "nix.dictate"."""
    low, r = text.lower(), right.lower()
    lo = max(0, start - len(r) + 1)
    i = low.find(r, lo)
    while i != -1 and i <= start:
        if i + len(r) >= end:
            return True
        i = low.find(r, i + 1)
    return False


def apply_wordlist(text):
    """Replace misheard names with their right spelling, each spot at most once."""
    if not text:
        return text
    compiled = _load()
    if not compiled:
        return text
    rx, rights = compiled

    def repl(m):
        right = rights[int(m.lastgroup[1:])]
        if _already_right(m.string, m.start(), m.end(), right):
            return m.group(0)
        return right

    return rx.sub(repl, text)
