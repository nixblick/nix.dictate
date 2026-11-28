"""Platform flags and per-user folders. No GUI or audio imports, so headless tools
(transcribe_file.py over SSH) can use them."""
import os
import sys
from pathlib import Path

IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

if IS_WINDOWS:
    # Settings roam with the profile; logs, failed clips and the model stay
    # on this machine.
    _roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    _local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    CONFIG_DIR = _roaming / "Dictate"
    STATE_DIR = _local / "Dictate"
    DATA_DIR = _local / "Dictate"
else:
    CONFIG_DIR = Path.home() / ".config" / "dictate"
    STATE_DIR = Path.home() / ".local" / "state" / "dictate"
    DATA_DIR = Path.home() / ".local" / "share" / "dictate"
CONFIG_PATH = CONFIG_DIR / "config.json"
LOG_PATH = STATE_DIR / "dictate.log"
RECORDINGS_DIR = DATA_DIR / "recordings"
