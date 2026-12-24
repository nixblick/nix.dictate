# Changelog — nix.dictate

All notable changes of nix.dictate. History before 0.1.0 is the original
[winidi/dictate](https://github.com/winidi/dictate) (see `git log`).

## [0.15.3] — 2026-12-24

### Security
- Text polishing: the llama.cpp runtime archives are checked against pinned SHA-256 sums
  (`_SHA256` in `polish.py`) before they are unpacked; a mismatch deletes the download and
  stops with an error.

### Fixed
- `windows-setup/einrichten.ps1` and `aktualisieren.ps1` fetched the code from the original
  repository, which now redirects to Brepper; they fetch nix.dictate now.

## [0.15.2] — 2026-12-18

### Fixed
- A long take stops being typed when the screen locks half way: the lock is looked at before
  every 40 words (live typing: before every bit).
- If the lock state cannot be read (no logind, `loginctl` fails), the log says so once. Typing
  goes on in that case, as before 0.15.1.

## [0.15.1] — 2026-12-18

### Fixed
- A take that finishes while the screen is locked is no longer typed into the lock screen's
  password field, where the text was lost. It stays in the Dictate window and in the saved take,
  and a notification says so. Linux reads logind's `LockedHint`.
- The hotkey no longer starts a recording while the screen is locked. A recording that is already
  running can still be stopped there.

## [0.15.0] — 2026-12-12

### Added
- The local speech model is freed after 10 idle minutes (about 950 MB) and loads again in the
  background as soon as a recording starts. `local_stt_idle_unload_min` in the config sets the
  minutes, 0 keeps the model loaded as before.

## [0.14.2] — 2026-12-02

### Changed
- README: nix.dictate is a personal tool, not a product (fixes and small changes for daily use,
  no release schedule, no marketing).

## [0.14.1] — 2026-12-02

### Fixed
- `install.sh`: the menu entry's categories pass `desktop-file-validate` (`Audio` without
  `AudioVideo` is an error there); now Utility and Accessibility.

## [0.14.0] — 2026-12-02

### Added
- `gui.py --hidden` starts straight into the tray (for autostart); without a tray it starts
  minimised.
- Starting Dictate a second time (menu, search) shows the window of the one already running
  instead of only saying it runs (local socket per user).

### Changed
- With a tray icon, closing the window hides it; Dictate keeps running, Quit is in the tray
  menu. A one-time hint says so. Without a tray, closing still ends Dictate.
- `install.sh`: the menu entry is called nix.dictate and has search keywords (dictate, Diktat,
  speech, …), so the search finds it by either name.
- README: GNOME needs the AppIndicator extension for the tray icon.

## [0.13.1] — 2026-12-02

### Fixed
- Live typing: nothing is typed while the hotkey is down. With Ctrl as hotkey, the tap to stop
  could land while a piece was being typed and turn its letters into shortcuts (Ctrl+C, Ctrl+D
  in a terminal); the wait gave up after 2 s, and the rest after the stop did not wait at all.
  `core.type_text(…, wait=)` now types in bits of four words and asks before each; Caps Lock
  and the layout are looked at once per text (the Caps Lock check takes ~300 ms). The rest and
  the Enter of a double tap go through the same gate.
- Live typing: a piece whose recognition failed was lost; the stop now recognises it again.
- The time until a piece appears is about 1-2 s after the pause, not 0.5 s.

## [0.13.0] — 2026-12-02

### Added
- Type along while speaking (Settings, off by default, `live_typing`): at every speech pause
  the words so far are recognised and typed, the rest at the stop. A pause is 0.7 s of quiet
  after at least 1.5 s of speech; quiet is measured against the take's own quiet level, so a
  soft voice works too. A piece without a pause is cut after 25 s at its quietest spot. Only in
  toggle mode, with the local model and without written text; otherwise the take goes as
  before. Replayed over saved takes: pieces of 3-12 s, each typed about 0.5 s after its pause.
  New module `live.py`, `Recorder.frames()`.

### Changed
- THIRD_PARTY.md: the original is taken up to `082ad90`, its last MIT commit; Brepper is named
  with its license.

## [0.12.2] — 2026-12-02

### Changed
- No more merges from upstream: winidi/dictate became Brepper (winidi/brepper-dictate) and is
  AGPLv3 with additional terms from commit `15c114e` on. nix.dictate stays MIT; it holds the
  original up to `082ad90`, the last MIT commit. CLAUDE.md, ARCHITECTURE.md and README say so.
- README: the Windows install clones nix.dictate instead of the original repository.

## [0.12.1] — 2026-12-01

### Added
- Double tap gets its own tone (three falling notes) instead of the stop tone, so you hear
  that the take goes out with Enter.

### Fixed
- Toggle mode: the stop tone came with the first tap, while a second tap (send with Enter)
  could still follow, which sounded like the end too early. It now waits out the double tap
  window (`double_tap_ms`) and sounds then, or right away with the second tap. Push-to-talk
  and a switched-off double tap keep the tone at the stop.

## [0.12.0] — 2026-11-30

### Added
- Start and stop tones (Settings, on by default, `sounds`). A suspended input needs 0.3-0.6 s
  after the start before it delivers sound (measured: every take after a pause began with
  0.34-0.43 s of silence or a startup pin, the first word was lost). The recorder now tells
  when real sound arrives (`Recorder.ready_after`, logged as "microphone delivered sound
  after …"), the start tone plays then, and until then the window says "Microphone
  starting… wait for the tone". A falling tone marks the stop.

## [0.11.1] — 2026-11-30

### Changed
- History list: the time sits in its own column and a wrapped take is indented beside it
  (`HistoryDelegate`; all parts drawn by the style, so both looks colour it as before).
- Word list: between the parts of a variant one comma or period is allowed besides spaces and
  hyphens. The recogniser writes "Ai, Gude" or "Ai. Gude"; the variant "Ai Gude" now covers both.

## [0.11.0] — 2026-11-30

### Added
- Settings → Microphone: record from a chosen input instead of the system default
  (`input_device`, empty = default). Linux lists the PipeWire sources via `wpctl` and points
  the stream at the node through `PIPEWIRE_NODE`; an unplugged choice falls back to the
  default and stays selected for when it is back. Windows and macOS list PortAudio inputs.

### Fixed
- "Earlier in this session" was empty after every restart, because the takes lived only in
  memory. When takes are kept (`save_recordings`), the window now fills the last take and the
  list from today's transcripts on start (`core.todays_transcripts`); nothing new is stored.
- The history list was about one and a half rows high and scrolled sideways for long takes;
  a click scrolled the text out of sight. Entries now wrap (up to ~140 characters, the full
  take in the tooltip), there is no sideways scrolling, and the list keeps room for about
  four entries.

## [0.10.2] — 2026-11-29

### Fixed
- Some inputs (seen on an HDA analog input after PipeWire resumes it) deliver the first
  0.3-0.6 s of a take pinned at full scale, about every second take. That is no sound, but it
  lit the clipping warning and gave the recogniser a hard step at the start. Such a block is
  now silenced (`core.strip_startup_pin`), and the level meter ignores it, so the clipping
  warning only shows real clipping.

## [0.10.1] — 2026-11-29

### Fixed
- Typing with Caps Lock on (ydotool, Wayland): every letter came out in the wrong case
  ("rÜCKMELDUNGEN AUS DER pRAXIS"). Dictate reads the Caps Lock LED, switches it off while it
  types and on again afterwards. `core.caps_lock_on()`.
- Toggle mode: a second tap within 0.5 s of the start (a double tap out of habit) ended the take
  at once with "nothing recognised". Such a tap is now ignored and the recording goes on.

### Changed
- Modern look in soft pastel colours instead of grey: ready is green, transcribing amber,
  errors orange, recording stays red; a light blue-grey window background; "2× tap = Enter"
  in the accent colour.

## [0.10.0] — 2026-11-29

### Added
- **Appearance** in Settings: *Classic* (as before, pixel for pixel) or *Modern*. Modern has a
  round status dot with an icon, the recording time large on the right, a segmented level meter,
  icon buttons in the header (names as tooltips), cards for the last take and the history, and
  "2× tap = Enter" in the info line (toggle mode). Light or dark follows the desktop. The Settings
  dialog and the other dialogs get the same look. Everything lives in the new `theme.py`;
  gui.py only has hooks, so merges from upstream stay small. Config key `theme`, default
  `classic`.
- Tray icon shows the state with a coloured dot: red while recording, amber while transcribing,
  red with "!" after an error (both looks).

## [0.9.0] — 2026-11-29

### Added
- Toggle mode: **double tap** the hotkey to stop and send. The take is typed as usual, then
  Enter is pressed (after a 0.2 s pause, so a terminal takes it as "send", not as a line in a
  paste). Tap twice and walk away; no waiting until the text is typed. Window 400 ms after the
  stopping tap (`double_tap_ms`, 0 = off); no trailing space before the Enter.
- `core.press_enter()` (ydotool, xdotool or pynput).

## [0.8.0] — 2026-11-29

### Added
- Tray menu **Word list suggestions…**: the candidates from your transcripts in a table. Tick,
  type the right spelling, add to `words.tsv`; or keep words as they are (`words-ok.txt`).
  Swiss spellings come ticked with their ß form filled in.
- The level meter turns orange with "too loud: turn the microphone down" while the input
  clips (peak ≥ 32000 of 32767, held 1.5 s), and the log notes a clipped take.

### Changed
- `wordlist_candidates.py` has `scan()`, `add_rules()` and `mark_ok()` for the app; the
  command line behaves as before.

## [0.7.0] — 2026-11-29

### Added
- `wordlist_candidates.py` spots words in Swiss spelling ("heisst", "Grossteil": ss where the
  German dictionary only knows ß), shows the ß form next to them and prints ready `words.tsv`
  lines, lower case first. Only when exactly one ss->ß change gives a known word.

## [0.6.1] — 2026-11-29

### Fixed
- Word list: a rule whose right spelling starts lower case keeps the capital at a sentence start
  ("heißt\theisst" turns "Heisst das?" into "Heißt das?", not "heißt das?"). Only real spelling
  fixes at a sentence start; a pure case fix ("Hinjas" -> "hinjas") still wins everywhere.

## [0.6.0] — 2026-11-28

### Changed
- Speaker split uses 3D-Speaker ERes2Net (Apache-2.0) instead of WeSpeaker ResNet34-LM. Measured
  on the first 11 minutes of a real two-person, one-microphone interview: about 15 of 18 turns
  went to the right person, where WeSpeaker put everything under one speaker. Download command
  in the README changed accordingly (~40 MB in all).
- `diarize.segments(..., embedding=PATH)` takes another embedding model for comparisons.

## [0.5.0] — 2026-11-28

### Added
- Transcribe a file from the app: **File…** in the window and **Transcribe a file…** in the tray.
  Uses the recognizer the app has already loaded (no second model in memory), shows progress in
  the status card and tray, opens the transcript when done.
- Speaker split, experimental: `transcribe_file.py --speakers [N] --names "A,B"` and a checkbox in
  the file dialog. New `diarize.py` (sherpa-onnx: pyannote segmentation + WeSpeaker embeddings),
  turns merged, overlaps cut, speakers numbered by first appearance. Output
  `<name>.speakers.parakeet.txt`. Models are downloaded by hand (README, "Who said what").
  Measured on a real 90-minute one-microphone interview: not usable yet (labels mixed); see README.
- Tests for speaker turns and names; 25 tests in all.

### Fixed
- `wordlist_candidates.py ... | head` no longer ends with a BrokenPipe traceback.

### Tried and left out
- Hotwords (sherpa-onnx `modified_beam_search` with a hotword list) on eight hard spots of the
  interview: one fix ("OpenClaw"), the beam search was ~1.6x slower and dropped whole sentences
  twice. The greedy decoder stays; the word list does the corrections.

## [0.4.0] — 2026-11-28

### Added
- Window: status card with the next step ("Tap Right Ctrl to start dictating"), elapsed time and
  a level meter while recording; settings at a glance in words (engine, recordings format, word
  list size); **Copy** for the last transcription; the earlier takes of this session (memory
  only, at most 8), click copies again; **Word list** and **Recordings** buttons in the header;
  version next to the title; colors for light and dark system themes; no layout jump when a
  recording starts.
- `wordlist_candidates.py`: words from your transcripts that no German or English dictionary
  knows, most frequent first with an example; `--ok WORD` keeps correct words quiet
  (`words-ok.txt`). Uses aspell, no new Python dependency.
- Tests for the window (offscreen) and the candidate finder; 20 tests in all.

### Fixed
- Word list: corrections that differ only in case now apply ("Nixblick Analytics" ->
  "nixblick Analytics", "Hinjas" -> "hinjas"); before, any spot that matched the right
  spelling case-insensitively was left alone. Still no doubling (".Gitignore" -> ".gitignore").

## [0.3.0] — 2026-11-28

### Fixed (code review of the nix.dictate additions)
- Word list: a spot that already reads right is left alone at its start too ("nix.dictate" no
  longer becomes "nix.dictate.dictate"); the variant with the most letters wins (before: longest
  escaped pattern); a BOM no longer gets typed; a non-UTF-8 file is reported once, not per take.
- German layout via ydotool: `@ € | < > { } [ ] \ ~ ² ³ µ ^` are typed through AltGr / key codes
  instead of being dropped; decomposed umlauts (NFD) and `°` work; `½`-style characters are no
  longer cut to their first part. Characters with no key raise a notification, and the log keeps
  only their number — dictated text never goes to the log.
- Layout detection reads GNOME's active input source (`mru-sources`), accepts `at`, keeps
  `nodeadkeys` apart and leaves Neo and other variants alone; `ydotool_layout` overrides it.
- Saved takes: names are reserved exclusively, so takes in the same second never overwrite each
  other; day folder and name come from one clock read; folders 700, audio and transcripts 600.
- Recordings default to the data folder (`%LOCALAPPDATA%\Dictate\recordings` on Windows).
- `transcribe_file.py` runs headless (SSH): paths and word list moved to `paths.py` / `textfix.py`
  without GUI or audio imports. It writes `<name>.part` and renames at the end, and refuses to
  overwrite an existing transcript without `--force`. `*.parakeet.txt` is in `.gitignore`.

### Added
- Tray menu: **Edit word list** (creates it from the example on first use) and **Open recordings**.
- `append_space` (default on): a space after each take, so takes don't stick together.
- Window, tray and dialogs are titled nix.dictate.
- Tests: `.venv/bin/python -m unittest discover -s tests` (word list, QWERTZ plan, parallel
  takes, headless import).
- README pixel of nixblick Analytics (cookie-free, noted in the README); the app sends nothing.

### Changed
- `recordings_format` defaults to `mp3`.

## [0.2.0] — 2026-11-28

### Added (from upstream winidi/dictate, merged with its authorship)
- Pie menu to pick a dictation mode while speaking, optional "written text" polishing through a
  local Gemma 4 model (llama.cpp), German user interface, Windows support and setup kit.

### Changed
- The QWERTZ mapping, saved takes and the word list work inside the new upstream code paths;
  THIRD_PARTY.md lists llama.cpp and Gemma 4.

## [0.1.0] — 2026-11-28

First release as nix.dictate, continuing winidi/dictate (MIT) at commit 56ac487.

### Added
- Word list `~/.config/dictate/words.tsv` fixes misheard names in every take and in
  `transcribe_file.py`; one pass, longest variant first, already-right spots untouched.
  Example in `words.example.tsv`.
- Every take can be kept as MP3, FLAC or WAV with its transcript next to it
  (`save_recordings`, `recordings_dir`, `recordings_format`), written before transcription.
- `transcribe_file.py`: offline Parakeet transcription of any ffmpeg-readable file into
  `[hh:mm:ss] text` lines, cut at pauses.
- `THIRD_PARTY.md` with the licenses of all dependencies and the speech model.

### Fixed
- German keyboards on Wayland: `ydotool` typed US scancodes (z/y swapped, umlauts lost,
  `?` became `_`); characters are now mapped to their QWERTZ keys.

### Changed
- Project renamed to nix.dictate, README credits winidi/dictate; LICENSE keeps the original
  copyright and adds nixblick / creaVisions.
