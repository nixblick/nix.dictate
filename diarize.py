"""Who spoke when: offline speaker diarization with sherpa-onnx (pyannote segmentation +
3D-Speaker ERes2Net embeddings), for interviews and meetings transcribed from a file.

No GUI or audio-device imports, so it runs headless. Models live in
<data dir>/models/diarization/ (not in the repo):
  segmentation.int8.onnx  pyannote segmentation 3.0 (MIT)
  embedding.onnx          3D-Speaker ERes2Net base (Apache-2.0)
On a real one-microphone interview, 3D-Speaker kept the two voices apart where
WeSpeaker ResNet34-LM (VoxCeleb) put everything under one speaker (28.11.2026).
"""
from pathlib import Path

import paths

MODEL_DIR = paths.DATA_DIR / "models" / "diarization"
SEGMENTATION = MODEL_DIR / "segmentation.int8.onnx"
EMBEDDING = MODEL_DIR / "embedding.onnx"
_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
DOWNLOADS = {
    "segmentation": f"{_RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
    "embedding": f"{_RELEASES}/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx",
}


def models_installed():
    return SEGMENTATION.is_file() and EMBEDDING.is_file()


def segments(audio, sample_rate, speakers=0, threads=4, progress=None, embedding=None):
    """[(start_s, end_s, speaker)] sorted by start. speakers=0 lets clustering decide.
    embedding: path of another speaker-embedding model (default EMBEDDING)."""
    import sherpa_onnx
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(SEGMENTATION)),
            num_threads=threads,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding or EMBEDDING), num_threads=threads),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=speakers if speakers > 0 else -1, threshold=0.5),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError(f"diarization models missing or broken in {MODEL_DIR}")
    sd = sherpa_onnx.OfflineSpeakerDiarization(config)
    if sd.sample_rate != sample_rate:
        raise ValueError(f"diarization needs {sd.sample_rate} Hz audio, got {sample_rate}")

    def cb(done, total):
        if progress:
            progress(done, total)
        return 0

    result = sd.process(audio, callback=cb).sort_by_start_time()
    return [(r.start, r.end, r.speaker) for r in result]


def turns(segs, max_gap=1.0, min_len=0.3):
    """Merge diarization segments into speaker turns.

    - Overlaps are cut: a segment starts no earlier than the previous one ended, so no
      audio is transcribed twice.
    - Consecutive segments of the same speaker with a gap below max_gap become one turn.
    - Speakers are renumbered 1, 2, ... in order of first appearance.
    - Pieces shorter than min_len seconds after cutting are dropped.
    Returns [(start_s, end_s, speaker_no)].
    """
    order, out, last_end = {}, [], 0.0
    for start, end, spk in sorted(segs):
        start = max(start, last_end)
        if end - start < min_len:
            continue
        no = order.setdefault(spk, len(order) + 1)
        if out and out[-1][2] == no and start - out[-1][1] < max_gap:
            out[-1] = (out[-1][0], end, no)
        else:
            out.append((start, end, no))
        last_end = end
    return out


def speaker_names(names, count):
    """'Interviewer,André' -> {1: 'Interviewer', 2: 'André', 3: 'Speaker 3', ...}."""
    given = [n.strip() for n in (names or "").split(",") if n.strip()]
    return {i: given[i - 1] if i <= len(given) else f"Speaker {i}" for i in range(1, count + 1)}
