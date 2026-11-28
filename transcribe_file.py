#!/usr/bin/env python3
"""Transcribe an audio/video file offline with the local Parakeet model.

Usage: transcribe_file.py FILE [FILE ...] [-o OUT] [--chunk SECONDS] [--threads N]

Any format ffmpeg reads (mp3, m4a, wav, flac, ogg, mp4, ...). Writes
FILE-stem.parakeet.txt next to the input (or OUT for a single file): one line
per piece, "[hh:mm:ss] text", pieces cut at pauses. The ".parakeet" suffix
leaves room for a second transcript of the same file (e.g. ".whisper.txt").
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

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


def transcribe_pieces(rec: local_stt.LocalRecognizer, audio: np.ndarray, chunk_s: float):
    """Yield (start_seconds, text) per piece."""
    start = 0
    for piece in local_stt._split(audio, chunk_s):
        text = rec._decode(piece)
        if not text and len(piece) > local_stt.RETRY_CHUNK_S * local_stt.TARGET_SR:
            text = " ".join(t for t in map(rec._decode, local_stt._split(piece, local_stt.RETRY_CHUNK_S)) if t)
        yield start / local_stt.TARGET_SR, textfix.apply_wordlist(text)
        start += len(piece)


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline transcription with Parakeet (German).")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="output file (only with a single input)")
    ap.add_argument("--chunk", type=float, default=30.0,
                    help="max seconds per piece/timestamp (default 30, at most %d)" % local_stt.MAX_CHUNK_S)
    ap.add_argument("--threads", type=int, default=local_stt.DEFAULT_THREADS)
    ap.add_argument("-f", "--force", action="store_true", help="overwrite an existing transcript")
    a = ap.parse_args()
    if a.out and len(a.files) > 1:
        ap.error("-o works only with a single input file")
    chunk_s = max(5.0, min(a.chunk, float(local_stt.MAX_CHUNK_S)))

    if not local_stt.model_installed():
        print(f"Model missing in {local_stt.MODEL_DIR} - download it once in Dictate's settings.", file=sys.stderr)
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
        out = a.out or f.with_name(f.stem + ".parakeet.txt")
        if out.exists() and not a.force:
            print(f"skip, {out} exists (use --force to overwrite)", file=sys.stderr)
            rc = 1
            continue
        t0 = time.monotonic()
        try:
            audio = load_audio(f)
        except RuntimeError as e:
            print(e, file=sys.stderr)
            rc = 1
            continue
        total = len(audio) / local_stt.TARGET_SR
        print(f"{f.name}: {stamp(total)} audio", file=sys.stderr, flush=True)
        # Write to .part and rename at the end: an interrupted run never leaves a
        # truncated transcript under the real name.
        part = out.with_name(out.name + ".part")
        with open(part, "w", encoding="utf-8") as fh:
            for start, text in transcribe_pieces(rec, audio, chunk_s):
                if text:
                    fh.write(f"[{stamp(start)}] {text}\n")
                    fh.flush()
                print(f"\r  {stamp(start)} / {stamp(total)}", end="", file=sys.stderr, flush=True)
        os.chmod(part, 0o600)
        os.replace(part, out)
        print(f"\r  done in {time.monotonic() - t0:.0f} s -> {out}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
