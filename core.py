"""Shared dictation core: config, recording, transcription, typing."""
import io
import json
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np
import requests
import sounddevice as sd
from pynput import keyboard

from i18n import tr

from paths import (IS_WINDOWS, IS_MACOS, IS_LINUX, CONFIG_DIR, STATE_DIR, DATA_DIR,  # noqa: F401
                   CONFIG_PATH, LOG_PATH, RECORDINGS_DIR)

SAMPLE_RATE = 16000
CHANNELS = 1

PROVIDERS = {
    "groq": {
        "label":         "Groq",
        "url":           "https://api.groq.com/openai/v1/audio/transcriptions",
        "models_url":    "https://api.groq.com/openai/v1/models",
        "key_field":     "api_key",
        "key_prefix":    "gsk_",
        "default_model": "whisper-large-v3-turbo",
        "models": [
            ("whisper-large-v3-turbo (fastest)",   "whisper-large-v3-turbo"),
            ("whisper-large-v3 (most accurate)",    "whisper-large-v3"),
        ],
        "is_local":      False,
    },
    "openai": {
        "label":         "OpenAI",
        "url":           "https://api.openai.com/v1/audio/transcriptions",
        "models_url":    "https://api.openai.com/v1/models",
        "key_field":     "openai_api_key",
        "key_prefix":    "sk-",
        "default_model": "gpt-4o-mini-transcribe",
        "models": [
            ("gpt-4o-mini-transcribe (fast · cheap)", "gpt-4o-mini-transcribe"),
            ("gpt-4o-transcribe (best quality)",      "gpt-4o-transcribe"),
            ("whisper-1 (classic)",                   "whisper-1"),
        ],
        "is_local":      False,
    },
    "yorik": {
        "label":         "Yorik (home server)",
        "url":           "http://127.0.0.1:8000/v1/audio/transcriptions",
        "models_url":    None,
        "key_field":     "yorik_token",
        "key_prefix":    "yk_",
        "default_model": "parakeet",
        "models": [("Yorik's configured engine (Parakeet, CPU)", "parakeet")],
        "is_local":      False,
        "url_field":     "yorik_url",   # base URL, editable in Settings
    },
    "parakeet_local": {
        "label":         "Local (Parakeet DE, CPU offline)",
        "url":           None,
        "models_url":    None,
        "key_field":     None,
        "key_prefix":    None,
        "default_model": "parakeet-primeline-int8",
        "models": [("parakeet-primeline (German, int8)", "parakeet-primeline-int8")],
        "is_local":      True,
    },
}

# Backward-compat aliases used elsewhere in the codebase.
DEFAULT_PROVIDER = "groq"
DEFAULT_MODEL    = PROVIDERS[DEFAULT_PROVIDER]["default_model"]
GROQ_URL         = PROVIDERS["groq"]["url"]
GROQ_MODELS_URL  = PROVIDERS["groq"]["models_url"]


log = logging.getLogger("dictate")


def setup_logging():
    """Every recording leaves one line in LOG_PATH, so a dictation that went
    nowhere can be traced afterwards. Never logs transcribed text."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)

KEY_MAP = {f"f{i}": {getattr(keyboard.Key, f"f{i}")} for i in range(1, 13)}
KEY_MAP.update({
    "pause":       {keyboard.Key.pause},
    "scroll_lock": {keyboard.Key.scroll_lock},
    "insert":      {keyboard.Key.insert},
    "home":        {keyboard.Key.home},
    "end":         {keyboard.Key.end},
    "page_up":     {keyboard.Key.page_up},
    "page_down":   {keyboard.Key.page_down},
    "caps_lock":   {keyboard.Key.caps_lock},
    "ctrl":        {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r},
    "ctrl_l":      {keyboard.Key.ctrl_l},
    "ctrl_r":      {keyboard.Key.ctrl_r},
    "alt":         {keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r},
    "alt_l":       {keyboard.Key.alt_l},
    "alt_r":       {keyboard.Key.alt_r, keyboard.Key.alt_gr},
    "shift":       {keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r},
    "super":       {keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r},
    # Mouse-side buttons. Sentinels are tuples: evdev_listener emits the
    # Linux button names, the pynput mouse listener (Windows, macOS, X11)
    # emits ("mouse", "x1") / ("mouse", "x2") for the two thumb buttons
    # Windows calls XBUTTON1 (back) and XBUTTON2 (forward). Logitech's
    # BTN_SIDE/BTN_EXTRA are the same two physical buttons, so both names
    # accept them. mouse_task has no pynput equivalent.
    "mouse_back":    {("mouse", "back"),    ("mouse", "x1")},
    "mouse_forward": {("mouse", "forward"), ("mouse", "x2")},
    "mouse_side":    {("mouse", "side"),    ("mouse", "x1")},
    "mouse_extra":   {("mouse", "extra"),   ("mouse", "x2")},
    "mouse_task":    {("mouse", "task")},
})

# Hotkeys the pynput backend (everything but Linux-evdev) cannot deliver.
EVDEV_ONLY_KEYS = {"mouse_task"}

DEFAULT_CONFIG = {
    "provider":              DEFAULT_PROVIDER,
    "api_key":               "",   # Groq key (kept name for backward compat)
    "openai_api_key":        "",   # OpenAI key
    "mode":                  "ptt",
    "key":                   "f9",
    "model":                 DEFAULT_MODEL,
    "threshold":             2.0,   # seconds; a shorter hold is discarded
    "local_stt_num_threads": 4,    # sherpa-onnx CPU thread count for parakeet_local
    "local_stt_idle_unload_min": 10,  # free the local model (~1 GB) after idle minutes; 0 = never
    "ui_language":           "auto",   # auto (system) | en | de
    "theme":                 "classic",  # classic | modern (theme.py)
    "yorik_url":             "http://127.0.0.1:8000",  # Yorik base URL (provider "yorik")
    "yorik_token":           "",   # personal API token from Yorik Settings → API tokens
    "save_recordings":       False,  # keep every take as audio + transcript for replay / a second pass
    "recordings_dir":        "",     # empty = ~/.local/share/dictate/recordings
    "recordings_format":     "mp3",  # mp3 (plays everywhere), flac (lossless) or wav
    "append_space":          True,   # type a space after each take, so consecutive takes don't stick together
    "double_tap_ms":         400,    # toggle mode: a second tap this soon after the stop presses Enter after the text; 0 = off
    "sounds":                True,   # a tone once the microphone delivers sound (speak after it) and at the stop
    "live_typing":           False,  # type each piece at a speech pause while still recording (live.py)
    "input_device":          "",     # microphone; "" = system default (Linux: PipeWire node name, else device name)
    "ydotool_layout":        "auto", # Wayland typing: auto (GNOME detection), de, de-nodeadkeys or us (no mapping)
    # Optional polishing of the transcript through a local Gemma 4 model
    # (see polish.py). Off by default; nothing is downloaded until the user
    # asks for it in Settings.
    "polish_enabled":        False,
    "polish_backend":        "builtin", # builtin (Dictate's own llama-server) | external (a server already running)
    "polish_external_url":   "http://127.0.0.1:11434/v1",  # OpenAI-compatible base URL (Ollama default)
    "polish_external_model": "",       # model name the external server expects, e.g. "gemma4:e2b"
    "polish_external_key":   "",       # API key, if the server wants one
    "polish_model":          "gemma4-e2b-q4",
    "polish_device":         "auto",   # auto | cuda | vulkan | cpu
    "polish_threads":        4,        # CPU threads for llama-server
    "polish_timeout":        8.0,      # seconds; after that the raw text is typed
    "polish_style":          "",       # the user's own texts as a style sample
    "polish_vocabulary":     "",       # names and terms, one per line; fixes sound-alike misspellings
    "polish_signature":      "",       # added word for word to modes with {signature}; "" -> none
    "polish_default_instructions": "", # "" -> polish.DEFAULT_INSTRUCTIONS
    "polish_profiles":       None,     # None -> polish.DEFAULT_PROFILES
    "polish_modes":          None,     # pie-menu modes; None -> pie.DEFAULT_MODES, [] -> no pie
}

from textfix import WORDLIST_PATH, apply_wordlist, ensure_wordlist  # noqa: E402,F401


_REC_FORMATS = {"flac": ("FLAC", "PCM_16"), "wav": ("WAV", "PCM_16"), "mp3": ("MP3", "MPEG_LAYER_III")}


def recordings_base(cfg):
    """Folder that holds the kept takes (one subfolder per day)."""
    return Path(cfg.get("recordings_dir") or RECORDINGS_DIR).expanduser()


def _reserve(day, stem, ext):
    """Create <day>/<stem>.<ext> exclusively (mode 600) so parallel takes never share a name."""
    n = 0
    while True:
        path = day / (f"{stem}.{ext}" if n == 0 else f"{stem}-{n}.{ext}")
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            return path
        except FileExistsError:
            n += 1


def save_recording(audio, cfg):
    """Write a take to <dir>/<YYYY-MM-DD>/<HHMMSS>.<fmt> before it is transcribed,
    so the audio survives a failed or wrong transcription. Returns the path or None.
    Folder 700, files 600: dictations are private, wherever recordings_dir points."""
    if not cfg.get("save_recordings"):
        return None
    try:
        import time
        import soundfile as sf
        fmt = (cfg.get("recordings_format") or "flac").lower()
        if fmt not in _REC_FORMATS:
            fmt = "flac"
        now = time.localtime()  # one clock read: day folder and name always agree
        day = recordings_base(cfg) / time.strftime("%Y-%m-%d", now)
        day.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = _reserve(day, time.strftime("%H%M%S", now), fmt)
        major, sub = _REC_FORMATS[fmt]
        sf.write(str(path), np.asarray(audio).reshape(-1), SAMPLE_RATE, format=major, subtype=sub)
        os.chmod(path, 0o600)
        return path
    except Exception:
        log.exception("could not save recording")
        return None


def todays_transcripts(cfg, limit):
    """Today's kept transcripts, newest first: [("HH:MM", text)], at most `limit`.
    Only when takes are kept anyway (save_recordings), so the window's list survives a
    restart without storing anything new."""
    if not cfg.get("save_recordings"):
        return []
    import time
    day = recordings_base(cfg) / time.strftime("%Y-%m-%d")
    out = []
    try:
        for path in sorted(day.glob("*.txt"), key=lambda p: p.name, reverse=True):
            stem = path.name.split(".")[0]
            text = path.read_text(encoding="utf-8").strip()
            if text and len(stem) >= 4 and stem[:4].isdigit():
                out.append((f"{stem[:2]}:{stem[2:4]}", text))
                if len(out) >= limit:
                    break
    except OSError:
        log.exception("could not read today's transcripts")
    return out


def save_transcript(audio_path, text, cfg):
    """Write the transcript next to the saved audio as <stem>.<provider>.txt."""
    if not audio_path:
        return
    try:
        provider = cfg.get("provider", DEFAULT_PROVIDER)
        name = "parakeet" if provider == "parakeet_local" else provider
        out = audio_path.with_name(f"{audio_path.stem}.{name}.txt")
        out.write_text((text or "") + "\n", encoding="utf-8")
        os.chmod(out, 0o600)
    except Exception:
        log.exception("could not save transcript")


def provider_url(cfg, p):
    """Endpoint URL for an HTTP provider; Yorik's comes from the config."""
    if p.get("url_field"):
        base = (cfg.get(p["url_field"]) or "").strip().rstrip("/")
        if base:
            return base + "/v1/audio/transcriptions"
    return p["url"]


def provider_key(cfg):
    """Return a truthy value iff the selected provider is ready to use.

    HTTP providers need an API key. The local provider is 'ready' when the
    ONNX model files have been downloaded — no key, no network.
    """
    provider = cfg.get("provider", DEFAULT_PROVIDER)
    p = PROVIDERS.get(provider, PROVIDERS[DEFAULT_PROVIDER])
    if p.get("is_local"):
        try:
            import local_stt
            return "installed" if local_stt.model_installed() else ""
        except ImportError:
            return ""
    return cfg.get(p["key_field"], "")


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text()))
        except Exception:
            pass
    return cfg


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
    try:
        CONFIG_PATH.chmod(0o600)
    except Exception:
        pass


_notifier = None


def set_notifier(fn):
    """Route notify() through fn(msg, urgency, timeout_ms) instead of
    notify-send. The GUI registers its tray icon here on Windows and macOS,
    where there is no notify-send. fn is called from worker threads."""
    global _notifier
    _notifier = fn


def notify(msg, urgency="normal", timeout_ms=1500):
    if _notifier is not None:
        try:
            _notifier(msg, urgency, timeout_ms)
        except Exception:
            log.exception("notifier failed")
        return
    try:
        subprocess.run(
            ["notify-send", "-u", urgency, "-t", str(timeout_ms), "Dictate", msg],
            check=False,
        )
    except FileNotFoundError:
        pass


def screen_locked():
    """Linux: True while the session is locked (logind's LockedHint). False if unknown.
    Typed keys would land in the lock screen's password field and the text would be lost."""
    if not IS_LINUX:
        return False
    try:
        r = subprocess.run(["loginctl", "show-session", "auto", "-p", "LockedHint", "--value"],
                           capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        _lock_unknown(e)
        return False
    out = (r.stdout or "").strip()
    if r.returncode != 0 or out not in ("yes", "no"):
        _lock_unknown(f"loginctl exit {r.returncode}, answer {out!r}")
    return out == "yes"


_lock_unknown_logged = False


def _lock_unknown(why):
    """Say once that the lock state cannot be read. Typing goes on: without logind there is no
    way to tell, and a tool that then never types would be useless."""
    global _lock_unknown_logged
    if not _lock_unknown_logged:
        _lock_unknown_logged = True
        log.warning("lock state unknown (%s): takes are typed even if the screen is locked", why)


# ydotool types US-QWERTY scancodes. On a German layout the same physical key
# yields a different character, so we send the US character that sits on the
# key carrying the wanted German one (e.g. "ä" -> "'", "z" -> "y").
_DE_FROM_US = {
    "z": "y", "y": "z", "Z": "Y", "Y": "Z",
    "ä": "'", "Ä": '"', "ö": ";", "Ö": ":", "ü": "[", "Ü": "{",
    "ß": "-", "?": "_", "+": "]", "*": "}", "#": "\\", "'": "|",
    ";": "<", ":": ">", "-": "/", "_": "?",
    '"': "@", "§": "#", "&": "^", "/": "&", "(": "*", ")": "(", "=": ")",
    "°": "~",
}
# Unchanged on both layouts.
_DE_SAME = set("abcdefghijklmnopqrstuvwxABCDEFGHIJKLMNOPQRSTUVWX0123456789 \n\t.,!$%")
# Reachable only with AltGr (right Alt, key 100) or the extra ISO key (86): sent as raw key codes.
_ALTGR, _SHIFT, _ISO = 100, 42, 86
_DE_KEYS = {
    "@": (_ALTGR, 16), "€": (_ALTGR, 18), "|": (_ALTGR, _ISO), "{": (_ALTGR, 8), "[": (_ALTGR, 9),
    "]": (_ALTGR, 10), "}": (_ALTGR, 11), "\\": (_ALTGR, 12), "~": (_ALTGR, 27), "²": (_ALTGR, 3),
    "³": (_ALTGR, 4), "µ": (_ALTGR, 50), "<": (_ISO,), ">": (_SHIFT, _ISO),
    "^": (41,),
}
# On the standard German layout these are dead keys: a following space makes them plain.
# The nodeadkeys variant types them directly.
_DE_DEAD = {"^", "~"}
_TYPO = {"’": "'", "‘": "'", "‚": "'", "„": '"', "“": '"',
         "”": '"', "«": '"', "»": '"', "–": "-", "—": "-",
         "…": "...", " ": " "}


def _key_events(codes, dead=False):
    """(100, 16) -> press all in order, release in reverse; dead=True adds a space tap."""
    ev = [f"{c}:1" for c in codes] + [f"{c}:0" for c in reversed(codes)]
    return ev + ["57:1", "57:0"] if dead else ev


def _gsettings(key):
    try:
        return subprocess.run(["gsettings", "get", "org.gnome.desktop.input-sources", key],
                              capture_output=True, text=True, timeout=2).stdout
    except Exception:
        return ""


def _xkb_layout():
    """'de' when the active layout is German/Austrian QWERTZ (no variant or nodeadkeys),
    else the layout name or None. Setting ydotool_layout (auto|de|us) overrides detection.
    GNOME lists the active source first in mru-sources; without it, the first source."""
    forced = (load_config().get("ydotool_layout") or "auto").lower()
    if forced != "auto":
        return forced
    import re
    for key in ("mru-sources", "sources"):
        m = re.search(r"\('xkb',\s*'([a-z]+)(?:\+([\w-]+))?'", _gsettings(key))
        if m:
            layout, variant = m.group(1), m.group(2)
            if layout in ("de", "at") and variant is None:
                return "de"
            if layout in ("de", "at") and variant == "nodeadkeys":
                return "de-nodeadkeys"
            return layout + (f"+{variant}" if variant else "")
    return None


def to_ydotool_de(text, dead_keys=True):
    """Plan how ydotool types text on a German layout.
    Returns (segments, dropped): segments are ("type", str) for `ydotool type` and
    ("key", [events]) for `ydotool key`; dropped counts characters with no key at all
    (other scripts such as Cyrillic). The text itself is never logged."""
    import unicodedata
    segments, buf, dropped = [], [], 0

    def flush():
        if buf:
            segments.append(("type", "".join(buf)))
            buf.clear()

    def add(c):
        nonlocal dropped
        if c in _DE_FROM_US:
            buf.append(_DE_FROM_US[c])
        elif c in _DE_SAME:
            buf.append(c)
        elif c in _DE_KEYS:
            flush()
            segments.append(("key", _key_events(_DE_KEYS[c], dead_keys and c in _DE_DEAD)))
        else:
            # é -> e, but keep the whole base (NFD minus combining marks, not NFKD's first char)
            base = "".join(x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x))
            if base and base != c and all(x in _DE_FROM_US or x in _DE_SAME or x in _DE_KEYS for x in base):
                for x in base:
                    add(x)
            else:
                dropped += 1

    for ch in unicodedata.normalize("NFC", text):
        for c in _TYPO.get(ch, ch):
            add(c)
    flush()
    return segments, dropped


def _ydotool_type_de(text, dead_keys=True):
    """Type text on a German layout; returns ydotool's first non-zero exit code or 0."""
    segments, dropped = to_ydotool_de(text, dead_keys)
    if dropped:
        log.warning("%d characters have no key on the German layout and were left out", dropped)
        notify(tr("{n} characters could not be typed (no key on this layout)", n=dropped),
               urgency="normal", timeout_ms=4000)
    for kind, payload in segments:
        cmd = ["ydotool", "type", "--key-delay", "0", "--", payload] if kind == "type" \
            else ["ydotool", "key", "--key-delay", "0", *payload]
        r = subprocess.run(cmd, check=False, stderr=subprocess.DEVNULL)
        if r.returncode != 0:
            return r.returncode
    return 0


# Keep real keystrokes in terminals: they handle them reliably, and a paste there
# can raise a multi-line warning or end up collapsed by the shell's input line.
WINDOWS_TERMINALS = {"windowsterminal", "openconsole", "conhost", "cmd", "powershell", "pwsh",
                     "wezterm-gui", "alacritty", "mintty", "putty"}


def caps_lock_on():
    """Linux: True when a keyboard's Caps Lock LED is lit, False when none is, None if unknown
    (no evdev, no keyboard with that LED, or no access to /dev/input)."""
    try:
        import evdev
        from evdev import ecodes
    except Exception:
        return None
    seen = False
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except Exception:
            continue
        try:
            if "ydotool" in (dev.name or "").lower():
                continue
            if ecodes.LED_CAPSL not in dev.capabilities().get(ecodes.EV_LED, []):
                continue
            seen = True
            if ecodes.LED_CAPSL in dev.leds():
                return True
        except Exception:
            continue
        finally:
            dev.close()
    return False if seen else None


def _ydotool_caps_toggle():
    subprocess.run(["ydotool", "key", "58:1", "58:0"], check=False, stderr=subprocess.DEVNULL)


TYPE_CHUNK_WORDS = 4  # with `wait`, text is typed in bits of this many words
TYPE_CHECK_WORDS = 40  # without it, in bits of this many: the lock is looked at before each


def split_words(text, n=TYPE_CHUNK_WORDS):
    """Text in bits of n words, each with the whitespace before its words; joined they give text."""
    words = re.findall(r"\s*\S+|\s+$", text)
    return ["".join(words[i:i + n]) for i in range(0, len(words), n)] or [text]


def type_text(text, app="", wait=None):
    """Put text into the focused window. app is its program name, if known.

    wait: called before each bit of a few words; typing goes on only while it returns True.
    Live typing waits there for the hotkey to be let go, since a held Ctrl would turn the
    letters into shortcuts. Caps Lock and the layout are looked at once for the whole text."""
    if not text:
        return
    bits = split_words(text) if wait else split_words(text, TYPE_CHECK_WORDS)
    go = wait or (lambda: True)
    if IS_WINDOWS and app and app.lower() not in WINDOWS_TERMINALS:
        try:
            import winclip
            if not go():
                return
            winclip.paste(text)
            log.info("pasted %d chars into %s", len(text), app)
            return
        except Exception:
            log.exception("paste failed, typing instead")
    # xdotool respects the active XKB layout (correct German umlauts, no y/z
    # swap on QWERTZ). Prefer it on X11 where it actually works. On Wayland,
    # native windows ignore XTEST so we must fall back to ydotool, which
    # writes raw US-QWERTY scancodes via /dev/uinput — layout-agnostic and
    # therefore wrong for non-US keyboards, but there is no better option
    # for global typing into native Wayland windows today.
    if IS_WINDOWS or IS_MACOS:
        # Windows / macOS: no xdotool or ydotool; pynput types through the
        # OS input API (SendInput with Unicode on Windows), so umlauts and
        # any layout come out right.
        try:
            for bit in bits:
                if not go():
                    return
                keyboard.Controller().type(bit)
        except Exception as e:
            log.exception("typing failed")
            notify(tr("Typing failed ({err})", err=e), urgency="critical", timeout_ms=5000)
        return
    def locked(done=0):
        """Looked at before every bit: a long take must stop when the screen locks half way."""
        if not screen_locked():
            return False
        log.warning("screen is locked: stopped after %d of %d chars (all of it is in the window and the saved take)",
                    done, len(text))
        notify(tr("Screen locked — text not typed, it is in the Dictate window"), urgency="critical", timeout_ms=10000)
        return True

    if locked():
        return
    on_x11 = os.environ.get("XDG_SESSION_TYPE") == "x11"
    tools = ["xdotool", "ydotool"] if on_x11 else ["ydotool", "xdotool"]
    for tool in tools:
        try:
            if tool == "xdotool":
                r = subprocess.CompletedProcess([], 0)
                for i, bit in enumerate(bits):
                    if not go() or (i and locked(len("".join(bits[:i])))):
                        break
                    r = subprocess.run(["xdotool", "type", "--delay", "0", "--", bit], check=False)
                    if r.returncode != 0:
                        break
            else:
                # ydotool sends raw keys: with Caps Lock on every letter comes out in the wrong
                # case ("rÜCKMELDUNGEN"). Switch it off for the take, then back on.
                caps = caps_lock_on()
                if caps:
                    _ydotool_caps_toggle()
                    log.info("caps lock was on: off while typing, on again afterwards")
                try:
                    layout = _xkb_layout()
                    r = subprocess.CompletedProcess([], 0)
                    for i, bit in enumerate(bits):
                        if not go() or (i and locked(len("".join(bits[:i])))):
                            break
                        if layout in ("de", "de-nodeadkeys"):
                            r = subprocess.CompletedProcess([], _ydotool_type_de(bit, layout == "de"))
                        else:
                            r = subprocess.run(
                                ["ydotool", "type", "--key-delay", "0", "--", bit],
                                check=False,
                                stderr=subprocess.DEVNULL,
                            )
                        if r.returncode != 0:
                            break
                finally:
                    if caps:
                        _ydotool_caps_toggle()
            if r.returncode != 0:
                log.error("%s exited with %s — text not typed", tool, r.returncode)
                notify(tr("Typing failed ({tool} exit {code})", tool=tool, code=r.returncode), urgency="critical", timeout_ms=5000)
            return
        except FileNotFoundError:
            continue


def press_enter():
    """Press Enter in the focused window (sends a dictated prompt)."""
    if IS_WINDOWS or IS_MACOS:
        try:
            kb = keyboard.Controller()
            kb.press(keyboard.Key.enter)
            kb.release(keyboard.Key.enter)
        except Exception:
            log.exception("Enter failed")
        return
    on_x11 = os.environ.get("XDG_SESSION_TYPE") == "x11"
    cmds = {"xdotool": ["xdotool", "key", "Return"], "ydotool": ["ydotool", "key", "28:1", "28:0"]}
    for tool in (["xdotool", "ydotool"] if on_x11 else ["ydotool", "xdotool"]):
        try:
            r = subprocess.run(cmds[tool], check=False, stderr=subprocess.DEVNULL)
            if r.returncode != 0:
                log.error("%s exited with %s — Enter not pressed", tool, r.returncode)
            return
        except FileNotFoundError:
            continue


TONE_RATE = 48000


def _tone(freqs, each_s=0.07, volume=0.18):
    """Short soft beep: one sine per frequency, each faded in and out (no clicks)."""
    parts = []
    for f in freqs:
        t = np.arange(int(TONE_RATE * each_s)) / TONE_RATE
        fade = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.012)
        parts.append(np.sin(2 * np.pi * f * t) * fade * volume)
    return np.concatenate(parts).astype(np.float32)


TONES = {
    "start": (660, 880),        # rising: speak now
    "stop": (880, 660),         # falling: done
    "sent": (880, 660, 440),    # falling further: done and sent with Enter (double tap)
}


def play_tone(kind):
    """Play the start or stop tone without blocking the caller (opening the output can take a moment)."""
    def run():
        try:
            sd.play(_tone(TONES[kind]), TONE_RATE)
        except Exception:
            log.exception("could not play the %s tone", kind)
    threading.Thread(target=run, daemon=True).start()


PINNED = 32000          # |int16| at or above this counts as pinned to full scale
PIN_MAX_S = 1.0         # a startup pin is looked for only this far into the take


def strip_startup_pin(audio):
    """Silence the full-scale block some inputs deliver right after the stream starts.

    Seen on an HDA analog input after PipeWire resumes it: the first 0.3-0.6 s of a
    take hold one value pinned at +32767 or -32768. That is no sound, yet it trips the
    clipping warning and hands the recogniser a hard step. A take whose first 20 ms are
    mostly pinned has that block zeroed up to the first unpinned sample; speech that
    clips later in the take is left alone. Returns the same array, changed in place."""
    a = audio.reshape(-1)
    lim = min(len(a), int(PIN_MAX_S * SAMPLE_RATE))
    head = min(lim, SAMPLE_RATE // 50)
    if head == 0:
        return audio
    pinned = np.abs(a[:lim].astype(np.int32)) >= PINNED
    if pinned[:head].mean() < 0.9:
        return audio
    free = np.flatnonzero(~pinned[head:])
    n = head + int(free[0]) if len(free) else lim
    a[:n] = 0
    log.info("startup pin: %.2fs of full-scale input at the start silenced", n / SAMPLE_RATE)
    return audio


def _wpctl_sources(names):
    """{id: text} of the audio sources `wpctl status` lists (names=True: node names)."""
    r = subprocess.run(["wpctl", "status"] + (["-n"] if names else []),
                       capture_output=True, text=True, timeout=3)
    out, section, in_audio = {}, False, False
    for line in r.stdout.splitlines():
        if line.strip() and not line[0].isspace() and not line.startswith(("│", "├", "└")):
            in_audio = line.strip().startswith("Audio")
            section = False
            continue
        bare = line.strip("│├└─ \t")
        if bare.endswith(":"):
            section = in_audio and bare == "Sources:"
            continue
        m = re.match(r"\*?\s*(\d+)\.\s+(.+?)\s*(\[vol:.*\])?$", bare)
        if section and m:
            out[m.group(1)] = m.group(2)
    return out


def list_inputs():
    """Microphones to choose from: [(label, input_device value)]. The system default
    ("") is not in the list. Linux asks PipeWire (wpctl), elsewhere PortAudio."""
    try:
        if IS_LINUX:
            labels, names = _wpctl_sources(False), _wpctl_sources(True)
            return [(labels[i], names[i]) for i in labels if i in names]
        api = sd.default.hostapi
        return [(d["name"], d["name"]) for d in sd.query_devices()
                if d["max_input_channels"] > 0 and d["hostapi"] == api]
    except Exception:
        log.exception("could not list the microphones")
        return []


def _input_target(device):
    """Point the next input stream at `device`; returns the sounddevice `device` argument.
    Linux goes through PipeWire's ALSA plugin, which reads PIPEWIRE_NODE when the stream
    opens and falls back to the default source if that node is gone (headset unplugged)."""
    if IS_LINUX:
        if device:
            os.environ["PIPEWIRE_NODE"] = device
        else:
            os.environ.pop("PIPEWIRE_NODE", None)
        return None
    return device or None


class Recorder:
    """Each recording is a "take" (stream + its frames). detach() hands the
    current take to the caller without touching PipeWire, so a new start()
    can never collide with a take that is still being finished on a worker
    thread (trailing buffer + slow PipeWire close)."""

    def __init__(self):
        self._take = None
        self.lock = threading.Lock()
        self._level = 0  # peak of the latest audio block, for the level meter
        self._ready_after = None  # seconds from start until the input delivered sound, None = not yet

    @property
    def recording(self):
        return self._take is not None

    def ready_after(self):
        """Seconds the input needed to deliver real sound in this take, or None while it is still waking up."""
        return self._ready_after if self._take is not None else None

    def level(self):
        """Peak (0..32767) of the most recent block while recording, else 0. Never blocks."""
        return self._level if self._take is not None else 0

    def start(self, device=""):
        with self.lock:
            if self._take is not None:
                return
            frames = []
            settled = [False]
            started = time.monotonic()
            self._ready_after = None

            def callback(indata, n, time_info, status):
                frames.append(indata.copy())
                # int32: abs(-32768) overflows in int16
                peaks = np.abs(indata.astype(np.int32))
                if not settled[0]:
                    # Waking the input takes 0.3-0.6 s on PipeWire: digital silence or a startup pin
                    # (see strip_startup_pin). No sound yet, so no level, no clip warning, not ready.
                    settled[0] = bool(len(indata)) and bool((peaks < PINNED).mean() > 0.5) \
                        and bool(peaks.max() > 0)
                    if not settled[0]:
                        self._level = 0
                        return
                    self._ready_after = time.monotonic() - started
                self._level = int(peaks.max()) if len(indata) else 0

            stream = sd.InputStream(
                device=_input_target(device),
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                callback=callback,
            )
            self._level = 0
            stream.start()
            self._take = (stream, frames)

    def frames(self):
        """The current take's list of audio blocks, still growing while it records, or None."""
        with self.lock:
            return self._take[1] if self._take is not None else None

    def detach(self):
        """Non-blocking: give up the current take (or None). Safe on the GUI thread."""
        with self.lock:
            take, self._take = self._take, None
            return take

    @staticmethod
    def finish(take):
        """Close a detached take and return its audio, or None if it has none.
        Blocks for hundreds of ms on PipeWire close — call from a worker."""
        if take is None:
            return None
        stream, frames = take
        try:
            stream.stop()
            stream.close()
        except Exception:
            # A vanished mic must not lose what was already captured.
            log.exception("closing input stream failed")
        if not frames:
            return None
        return strip_startup_pin(np.concatenate(frames, axis=0))

    def stop(self):
        return self.finish(self.detach())


def to_wav_bytes(audio):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())
    buf.seek(0)
    return buf


FAILED_DIR = LOG_PATH.parent / "failed"
FAILED_KEEP = 3


def keep_failed_audio(audio):
    """Save a recording that held sound but came back empty, so the failure
    can be replayed. Only the newest FAILED_KEEP files are kept."""
    try:
        import time
        FAILED_DIR.mkdir(parents=True, exist_ok=True)
        path = FAILED_DIR / time.strftime("%Y%m%d-%H%M%S.wav")
        path.write_bytes(to_wav_bytes(audio).getvalue())
        for old in sorted(FAILED_DIR.glob("*.wav"))[:-FAILED_KEEP]:
            old.unlink()
        log.info("kept failed recording as %s", path)
    except Exception:
        log.exception("could not keep failed recording")


def transcribe(audio, cfg):
    provider = cfg.get("provider", DEFAULT_PROVIDER)
    p = PROVIDERS.get(provider, PROVIDERS[DEFAULT_PROVIDER])
    if p.get("is_local"):
        import local_stt
        threads = int(cfg.get("local_stt_num_threads", local_stt.DEFAULT_THREADS))
        return local_stt.get_recognizer(num_threads=threads).transcribe(audio)
    # HTTP providers
    key = cfg.get(p["key_field"], "")
    model = cfg.get("model") or p["default_model"]
    wav = to_wav_bytes(audio)
    files = {"file": ("audio.wav", wav, "audio/wav")}
    data = {"model": model, "response_format": "text"}
    headers = {"Authorization": f"Bearer {key}"}
    r = requests.post(provider_url(cfg, p), files=files, data=data, headers=headers, timeout=30)
    r.raise_for_status()
    return r.text.strip()


def test_api_key(api_key, provider=DEFAULT_PROVIDER, cfg=None):
    p = PROVIDERS.get(provider, PROVIDERS[DEFAULT_PROVIDER])
    if provider == "yorik":
        # A token is valid when Yorik lists the caller's tokens with it.
        base = ((cfg or {}).get("yorik_url") or DEFAULT_CONFIG["yorik_url"]).strip().rstrip("/")
        try:
            r = requests.get(base + "/api/tokens", headers={"Authorization": f"Bearer {api_key}"}, timeout=10)
            return r.status_code == 200
        except Exception:
            return False
    if p.get("is_local") or not p.get("models_url"):
        return False  # no key to test — caller should not have called this
    try:
        r = requests.get(
            p["models_url"],
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=5,
        )
        return r.status_code == 200
    except Exception:
        return False
