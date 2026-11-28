#!/usr/bin/env python3
"""Transcribe an audio/video file offline with the local Parakeet model.

Usage: transcribe_file.py FILE [FILE ...] [-o OUT] [--chunk SECONDS] [--threads N]
                          [--speakers [N]] [--names "A,B"]

Any format ffmpeg reads (mp3, m4a, wav, flac, ogg, mp4, ...). Writes
FILE-stem.parakeet.txt next to the input (or OUT for a single file): one line
per piece, "[hh:mm:ss] text", pieces cut at pauses. The ".parakeet" suffix
leaves room for a second transcript of the same file (e.g. ".whisper.txt").

With --speakers the file is first split by speaker (diarize.py) and written to
FILE-stem.speakers.parakeet.txt: one line per speaker turn, "[hh:mm:ss] Speaker 1: text" (or the names from --names, in the
order the speakers first talk). --speakers without a number counts them itself.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import diarize
import local_stt
import textfix


def load_audio(path: Path) -> np.ndarray:
    """Decode any ffmpeg-readable file to float32 mono 16 kHz."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
           "-f", "f32le", "-ac", "1", "-ar", str(local_stt.TARGET_SR), "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg could not read {path}: {r.stderr.decode(errors='replace').strip()}")
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def stamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02}:{s % 3600 // 60:02}:{s % 60:02}"


def decode_piece(rec: local_stt.LocalRecognizer, piece: np.ndarray) -> str:
    """Text of one piece; a long piece that comes back empty is retried in shorter parts."""
    text = rec._decode(piece)
    if not text and len(piece) > local_stt.RETRY_CHUNK_S * local_stt.TARGET_SR:
        text = " ".join(t for t in map(rec._decode, local_stt._split(piece, local_stt.RETRY_CHUNK_S)) if t)
    return text


def transcribe_pieces(rec: local_stt.LocalRecognizer, audio: np.ndarray, chunk_s: float):
    """Yield (start_seconds, text) per piece."""
    start = 0
    for piece in local_stt._split(audio, chunk_s):
        yield start / local_stt.TARGET_SR, textfix.apply_wordlist(decode_piece(rec, piece))
        start += len(piece)


def transcribe_turns(rec: local_stt.LocalRecognizer, audio: np.ndarray, chunk_s: float, turns):
    """Yield (start_seconds, speaker_no, text) per speaker turn; long turns are cut at pauses."""
    sr = local_stt.TARGET_SR
    for start, end, spk in turns:
        turn = audio[int(start * sr):int(end * sr)]
        text = " ".join(t for t in (decode_piece(rec, p) for p in local_stt._split(turn, chunk_s)) if t)
        yield start, spk, textfix.apply_wordlist(text)


def default_out(f: Path, speakers: bool) -> Path:
    """<stem>.parakeet.txt, or <stem>.speakers.parakeet.txt with speaker split, next to f."""
    return f.with_name(f.stem + (".speakers.parakeet.txt" if speakers else ".parakeet.txt"))


def _print_progress(msg: str) -> None:
    print(f"\r  {msg}", end="" if "/" in msg else "\n", file=sys.stderr, flush=True)


def transcribe_to(rec: local_stt.LocalRecognizer, f: Path, out: Path, chunk_s: float = 30.0,
                  speakers=None, names: str = "", threads: int = local_stt.DEFAULT_THREADS,
                  progress=None) -> Path:
    """Transcribe file f into out (via out.part, mode 600). speakers=None: no speaker split;
    0: count speakers; N: N speakers. progress(msg) gets short status strings.
    Shared by the command line and the app (which passes its already loaded recognizer)."""
    say = progress or (lambda msg: None)
    audio = load_audio(f)
    total = len(audio) / local_stt.TARGET_SR
    say(f"{f.name}: {stamp(total)} audio")
    # Write to .part and rename at the end: an interrupted run never leaves a
    # truncated transcript under the real name.
    part = out.with_name(out.name + ".part")
    with open(part, "w", encoding="utf-8") as fh:
        os.chmod(part, 0o600)
        if speakers is None:
            for start, text in transcribe_pieces(rec, audio, chunk_s):
                if text:
                    fh.write(f"[{stamp(start)}] {text}\n")
                    fh.flush()
                say(f"{stamp(start)} / {stamp(total)}")
        else:
            say("who speaks when ...")
            turns = diarize.turns(diarize.segments(audio, local_stt.TARGET_SR, speakers, threads))
            labels = diarize.speaker_names(names, max((t[2] for t in turns), default=0))
            say(f"{len(labels)} speakers, {len(turns)} turns")
            for start, spk, text in transcribe_turns(rec, audio, chunk_s, turns):
                if text:
                    fh.write(f"[{stamp(start)}] {labels[spk]}: {text}\n")
                    fh.flush()
                say(f"{stamp(start)} / {stamp(total)}")
    os.replace(part, out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline transcription with Parakeet (German).")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="output file (only with a single input)")
    ap.add_argument("--chunk", type=float, default=30.0,
                    help="max seconds per piece/timestamp (default 30, at most %d)" % local_stt.MAX_CHUNK_S)
    ap.add_argument("--threads", type=int, default=local_stt.DEFAULT_THREADS)
    ap.add_argument("-f", "--force", action="store_true", help="overwrite an existing transcript")
    ap.add_argument("--speakers", type=int, nargs="?", const=0, default=None, metavar="N",
                    help="split by speaker first; N = number of speakers (without N: count them)")
    ap.add_argument("--names", default="", help='speaker names in order of first appearance, e.g. "Interviewer,Me"')
    a = ap.parse_args()
    if a.out and len(a.files) > 1:
        ap.error("-o works only with a single input file")
    chunk_s = max(5.0, min(a.chunk, float(local_stt.MAX_CHUNK_S)))

    if not local_stt.model_installed():
        print(f"Model missing in {local_stt.MODEL_DIR} - download it once in Dictate's settings.", file=sys.stderr)
        return 2
    if a.speakers is not None and not diarize.models_installed():
        print(f"Speaker models missing in {diarize.MODEL_DIR}:", file=sys.stderr)
        for name, url in diarize.DOWNLOADS.items():
            print(f"  {name}: {url}", file=sys.stderr)
        print("See README, section 'Who said what'.", file=sys.stderr)
        return 2
    rec = local_stt.get_recognizer(a.threads)
    rec.wait_ready()
    if not rec.is_ready():
        print(f"Model failed to load: {rec._load_error}", file=sys.stderr)
        return 2

    rc = 0
    for f in a.files:
        if not f.is_file():
            print(f"skip, not a file: {f}", file=sys.stderr)
            rc = 1
            continue
        out = a.out or default_out(f, a.speakers is not None)
        if out.exists() and not a.force:
            print(f"skip, {out} exists (use --force to overwrite)", file=sys.stderr)
            rc = 1
            continue
        t0 = time.monotonic()
        try:
            transcribe_to(rec, f, out, chunk_s, a.speakers, a.names, a.threads, progress=_print_progress)
        except RuntimeError as e:
            print(e, file=sys.stderr)
            rc = 1
            continue
        print(f"\r  done in {time.monotonic() - t0:.0f} s -> {out}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
