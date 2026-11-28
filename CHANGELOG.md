# Changelog — nix.dictate

All notable changes of nix.dictate. History before 0.1.0 is the original
[winidi/dictate](https://github.com/winidi/dictate) (see `git log`).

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
