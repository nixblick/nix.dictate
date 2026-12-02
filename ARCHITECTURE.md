# Architecture — nix.dictate

> Stand: 29.11.2026

## Overview

Voice dictation to keyboard on Linux (and Windows/macOS via pynput): a tray app records while a
hotkey is active, transcribes the take (offline Parakeet or a cloud Whisper API), fixes names via a
personal word list and types the text into the focused window. A second entry point transcribes
whole audio files.

## Tech stack

- **Language / runtime:** Python 3.10+
- **GUI:** PyQt6 (tray icon, settings dialog)
- **Audio:** sounddevice (PortAudio/PipeWire) in, soundfile out (MP3/FLAC/WAV)
- **Speech:** sherpa-onnx + parakeet-primeline int8 ONNX (offline, CPU); Groq / OpenAI / Yorik over HTTP
- **Input/output:** evdev hotkeys + ydotool typing on Wayland, pynput/xdotool on X11

## Components

```
gui.py              tray app: hotkey -> Recorder -> worker thread -> save -> transcribe -> word list -> type
core.py             config, Recorder, providers, type_text (QWERTZ mapping), word list, saving takes
local_stt.py        Parakeet via sherpa-onnx; long audio split at pauses (encoder limit ~400 s)
live.py             live typing: cuts the growing take at speech pauses, types piece by piece (no Qt)
theme.py            appearance: classic (unchanged) or modern (Fusion, palette, scoped QSS, icons, status dot)
evdev_listener.py   global hotkeys from /dev/input (Wayland), skips ydotool's own device
transcribe_file.py  file -> ffmpeg -> Parakeet -> "[hh:mm:ss] text" lines
dictate.py          CLI variant
```

User data lives outside the repo: `~/.config/dictate/` (config.json mode 600, words.tsv),
`~/.local/share/dictate/models/` (model), recordings in `recordings_dir`,
log in `~/.local/state/dictate/dictate.log`.

## Operation

`install.sh` installs system and Python packages and a desktop entry; the model is downloaded on
first use of the local provider. No server, no deployment.

## Status

Used daily by the maintainer (German, Wayland/GNOME, offline provider). The original
winidi/dictate is merged up to `082ad90`, its last MIT commit. From `15c114e` on it is Brepper
(winidi/brepper-dictate) under AGPLv3 with additional terms; nix.dictate does not merge it and
stays MIT. The modern look lives in `theme.py`; gui.py only has hooks (object references,
`apply_theme()`, a branch in `set_status`).
