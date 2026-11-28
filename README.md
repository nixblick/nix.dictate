# nix.dictate

Voice dictation to keyboard on Linux — cloud (Groq / OpenAI) or fully offline (Parakeet, German, CPU) —
tuned for German speakers who dictate technical text: your own word list, every take kept as audio,
and a file transcriber for interviews and meetings.

Tap a hotkey, speak, tap again — the transcribed text is typed wherever your cursor is. Works in any application (X11 and native Wayland alike), including editors, terminals, browsers, chat windows.

> **Based on [winidi/dictate](https://github.com/winidi/dictate)** (MIT), with its full commit
> history. nix.dictate is developed further by André ([nixblick](https://github.com/nixblick) /
> [creaVisions](https://www.creavisions.de)) together with [Claude Code](https://claude.com/claude-code).
> Thanks to winidi for the original tool.

## What nix.dictate adds

- **German keyboards**: on Wayland, `ydotool` types US scancodes; nix.dictate maps every character
  to the key it sits on with QWERTZ, so umlauts, ß, `z`/`y` and punctuation come out right.
- **Your own word list** (`~/.config/dictate/words.tsv`): fixes names the model mishears
  ("Pred 1" → "bretteins", "git Ignore" → ".gitignore"). Kept out of the repo; see
  [Word list](#word-list-names-the-model-mishears) and [`words.example.tsv`](words.example.tsv).
- **Every take kept** as MP3 / FLAC / WAV with its transcript next to it, to replay or to run a
  second engine (e.g. Whisper) over it.
- **`transcribe_file.py`**: offline transcription of long recordings into `[hh:mm:ss] text` lines.

## Features

- Push-to-talk or tap-to-toggle modes
- System tray icon with status (ready / recording / transcribing)
- Hotkey bound to any function key, modifier (Ctrl / Alt / Shift), or Logitech-style mouse side button
- Four transcription backends:
  - **Yorik** (home server) — sends the clip to a Yorik install on the LAN (`/v1/audio/transcriptions`, personal API token from Yorik's Settings → API tokens). One Parakeet for every device in the house; this machine carries no model.
  - **Groq** cloud — `whisper-large-v3-turbo`, `whisper-large-v3`
  - **OpenAI** cloud — `gpt-4o-mini-transcribe`, `gpt-4o-transcribe`, `whisper-1`
  - **Local** offline — `parakeet-primeline` (German fine-tune of `nvidia/parakeet-tdt-0.6b-v3`, int8 ONNX via [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)). CPU-only, ~50 ms decode for 2 s audio at 4 threads. No network, no API key.
- Optional minimum-hold threshold to ignore accidental modifier presses
- API keys stored locally in `~/.config/dictate/config.json` (mode 600)
- **Wayland-compatible**: uses `evdev` for key capture and `ydotool` for typing, falls back to `pynput`/`xdotool` on X11
- **Windows / macOS**: `pip install PyQt6 sounddevice pynput requests numpy` and run `python gui.py`; hotkeys and typing go through `pynput`. Pair it with the Yorik provider and the machine needs no model.

## Requirements

- Linux (X11 or Wayland — see the Wayland section below)
- Python 3.10+
- A microphone that PipeWire/PulseAudio can see
- Either a Groq API key (free tier at [console.groq.com](https://console.groq.com)), an OpenAI API key — or nothing at all: the Local provider needs no key and no network

## Install

```bash
git clone https://github.com/nixblick/nix.dictate.git
cd nix.dictate
./install.sh
```

The installer adds:

- system packages: `xdotool`, `ydotool`, `python3-evdev`, `libnotify-bin`, `python3-pip`, `libxcb-cursor0`, `libportaudio2`
- Python packages: `PyQt6`, `sounddevice`, `pynput`, `requests`, `numpy`, `sherpa-onnx`, `soundfile`, `huggingface_hub`
- membership in group `input` (needed for evdev on Wayland)
- a desktop entry so **Dictate** shows up in your app menu

The Parakeet ONNX model itself (~640 MB) is *not* downloaded by `install.sh` — the download is triggered on demand from Settings when you first pick the local backend, so users who only want cloud transcription don't pay the disk cost.

If the installer added you to the `input` group you must log out and back in for it to take effect (or reboot — see WAYLAND_NOTES.md for the `systemd-linger` gotcha that can defeat a plain logout).

## First run

Launch **Dictate** from the app menu (or `python3 gui.py`). On first launch you will be prompted to pick a provider and paste an API key.

## Usage

Default hotkey is **F9**. Hold it, speak, release. The transcription is typed at the cursor.

In **Settings** you can change:

- **Provider** — Groq, OpenAI, or Local (Parakeet DE)
- **Mode** — push-to-talk (hold) or toggle (tap to start / tap to stop)
- **Hotkey** — F1–F12, modifier keys (Ctrl / Alt / Shift / Super), or one of the Logitech-style mouse side buttons (`MOUSE BACK`, `MOUSE FORWARD`, `MOUSE SIDE`, `MOUSE EXTRA`, `MOUSE TASK`). Mouse buttons only work with the evdev backend (i.e. `input`-group setup complete).
- **Model** — provider-specific list (cloud only)
- **CPU threads** (Local only) — sherpa-onnx worker threads. 4 is the sweet spot on typical CPUs; more brings little benefit and starves the rest of the system.
- **Min hold to send** — recordings shorter than this duration are discarded. Recommended ~2.0s when bound to Ctrl / Alt / Shift so regular keyboard shortcuts do not trigger recording.

## Local (offline) transcription

Selecting the **Local (Parakeet DE, CPU offline)** provider gives you German dictation with no network at all. On first selection Settings shows a "Download model (~640 MB)" button — the ONNX weights come from the pinned HuggingFace revision of [`flozen1981/parakeet-primeline-onnx`](https://huggingface.co/flozen1981/parakeet-primeline-onnx) and land in `~/.local/share/dictate/models/parakeet-primeline-onnx/`.

Latency on a modest desktop CPU (measured on a Ryzen 9 workstation, 4 sherpa-onnx threads): about 50 ms decode for a 2 s clip, 100 ms for a 5 s clip. Model load + warmup happens once in the background at Dictate startup (~0.8 s).

Attribution (CC-BY-4.0): [primeline](https://huggingface.co/flozen1981/parakeet-primeline-onnx) (fine-tune), [NVIDIA](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (base model), [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (runtime).

## Word list (names the model mishears)

`~/.config/dictate/words.tsv` fixes names after transcription, for every take and for
`transcribe_file.py`. Start from the example and grow it with what the model gets wrong for you:

```bash
cp words.example.tsv ~/.config/dictate/words.tsv
```

Your list stays outside the repo (and `words.tsv` is in `.gitignore`, in case you keep a copy
here). One rule per line, `right<TAB>heard 1|heard 2|…`, `#` starts a comment:

```
bretteins	Pred 1|Pread 1|Bred 1
ChessAnimator	Chess Animator
```

Variants match case-insensitively as whole words, with any spaces or hyphens between their
parts ("Pred 1" also hits "PRED-1"); longer variants win. The file is re-read when it changes,
no restart needed.

## Keeping recordings and transcribing files

Set `"save_recordings": true` in `~/.config/dictate/config.json` to keep every take as
`<recordings_dir>/<YYYY-MM-DD>/<HHMMSS>.flac` (or `wav` / `mp3` via `recordings_format`) with its
transcript next to it as `<HHMMSS>.parakeet.txt`. The audio is written before transcription, so
it survives a failed one, and it can be fed to a second engine (e.g. Whisper) for comparison.
Nothing is deleted automatically.

For longer audio (interviews, meetings) use the file transcriber instead of a single take:

```bash
.venv/bin/python3 transcribe_file.py interview.m4a            # -> interview.parakeet.txt
.venv/bin/python3 transcribe_file.py a.mp3 b.wav --chunk 20   # one "[hh:mm:ss] text" line per piece
```

It reads anything ffmpeg reads, cuts at pauses (default at most 30 s per line) and runs offline
with the local Parakeet model (~1.2 GB RAM; 4.5 min of audio took 27 s on 4 threads).

## Wayland notes

On Wayland (GNOME Mutter in particular) the compositor does not forward global key events to XWayland, so `pynput`'s X-based listener sees nothing. Dictate works around this by reading `/dev/input/event*` directly via `evdev`. The `install.sh` script sets this up. Typing likewise uses `ydotool` (via `/dev/uinput`) because `xdotool` cannot type into native Wayland windows.

If a hotkey silently does nothing after install, the two things to check are:

1. `groups | grep input` — you must be in the `input` group in the current session. A fresh login is required; on Ubuntu the "Log out" menu item is often hidden when only one account exists, use `gnome-session-quit --logout --no-prompt` or reboot.
2. The Dictate GUI window has a status label. If it never turns "Recording" while you hold the hotkey, evdev is not receiving events. If it turns "Recording" but not "Transcribing" when you release, your microphone is not producing audio — see the troubleshooting section.

## Troubleshooting

**A dictation went nowhere**

- Every recording leaves one line in `~/.local/state/dictate/dictate.log` (length, peak level, characters, decode time — never the text). A failed one also raises a desktop notification: no audio frames, silent microphone (`peak` under 300 of 32768), nothing recognised, recording cancelled by another key or mouse button while the hotkey was held, or typing failed
- The local Parakeet model cannot take more than 400 s in one pass; recordings over 90 s are split at a pause and decoded in pieces. Quiet audio is raised in level before decoding, and a piece that still comes back empty is retried in 20 s parts
- A recording that had sound but produced no text is saved as a WAV in `~/.local/state/dictate/failed/`, so the failure can be replayed. This is your own voice on disk: only the newest 3 are kept, nothing is uploaded, and you can delete the folder at any time

**Hotkey does nothing / status never changes to "Recording..."**

- Verify `groups | grep input` in the same terminal you launched Dictate from
- Check the launcher output for `keyboard listener: evdev`. If it says `evdev unavailable (...) falling back to pynput`, evdev could not open `/dev/input/event*` and pynput will be silently blind on Wayland

**Status turns to "Transcribing..." but never returns to "Ready" (or comes back with empty text)**

- Your PipeWire default source may point at a device that is not currently plugged in. `wpctl status` shows both the runtime default (`*` next to a source) and the *configured* default at the bottom (`Default Configured Node Names`). If the configured default is a mic you have unplugged, `sd.rec()` will hang instead of falling back
- Fix with `wpctl set-default <ID>` for a live source, or pick an input in GNOME Sound Settings

**Text is transcribed (visible in the "Last transcription" pane) but nothing appears in your target window**

- `ydotool` is missing or `/dev/uinput` is not writable. Reinstall with `sudo apt install ydotool` and confirm `python3 -c 'import os; os.open("/dev/uinput", os.O_WRONLY)'` succeeds. On systemd systems membership in `input` should be enough

**GUI freezes for a few seconds when releasing the hotkey**

- Should not happen since the audio-stop + transcribe pipeline runs in a worker thread. If it does, check the launcher stderr for exceptions

See `WAYLAND_NOTES.md` for the longer story of the four combined bugs that had to be untangled to make this work on GNOME Wayland with NVIDIA.

## CLI variant

There is also a headless `dictate.py` (unchanged from initial release, uses `pynput` + `xdotool` directly) that reads the API key from the `GROQ_API_KEY` environment variable:

```bash
export GROQ_API_KEY=gsk_...
python3 dictate.py --mode ptt --key f9
```

The CLI variant only works on X11 for the reasons described above. Use `gui.py` on Wayland.

## Configuration file

`~/.config/dictate/config.json`:

```json
{
  "provider": "groq",
  "api_key": "gsk_...",
  "openai_api_key": "sk-...",
  "mode": "ptt",
  "key": "f9",
  "model": "whisper-large-v3-turbo",
  "threshold": 0.0,
  "local_stt_num_threads": 4
}
```

For `provider`, valid values are `"groq"`, `"openai"`, or `"parakeet_local"`.

## Secrets

API keys for the cloud providers live only in `~/.config/dictate/config.json` (mode 600), never in
this repo. The offline provider needs none. Nothing else is needed so far.

## License

MIT — see [LICENSE](LICENSE). The original code is © winidi, the nix.dictate changes are
© nixblick / creaVisions; both under the same MIT terms.

Third-party parts keep their own licenses — see [THIRD_PARTY.md](THIRD_PARTY.md) (PyQt6 is GPLv3,
the Parakeet model CC-BY-4.0).
