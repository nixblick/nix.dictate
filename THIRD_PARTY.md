# Third-party software and models

nix.dictate itself is MIT (see [LICENSE](LICENSE)). It does not bundle any of the parts below;
they are installed by `install.sh` / `pip` or downloaded on demand, and each keeps its own license.
Licenses as reported by the installed packages' metadata (28.11.2026).

## Origin

| Project | License | Note |
|---|---|---|
| [winidi/dictate](https://github.com/winidi/dictate) | MIT | The original tool; nix.dictate continues it with its full history up to commit `082ad90`, the last one under MIT. From `15c114e` on the original is Brepper ([winidi/brepper-dictate](https://github.com/winidi/brepper-dictate), AGPLv3 with additional terms); nix.dictate takes nothing from it. |

## Python packages

| Package | License |
|---|---|
| [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) | GPL-3.0-only (or commercial) |
| [pynput](https://github.com/moses-palmer/pynput) | LGPL-3.0 |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Apache-2.0 |
| [requests](https://github.com/psf/requests) | Apache-2.0 |
| [huggingface_hub](https://github.com/huggingface/huggingface_hub) | Apache-2.0 |
| [sounddevice](https://github.com/spatialaudio/python-sounddevice) | MIT |
| [soundfile](https://github.com/bastibe/python-soundfile) | BSD-3-Clause |
| [evdev](https://github.com/gvalkov/python-evdev) | BSD-3-Clause |
| [numpy](https://numpy.org) | BSD-3-Clause (and bundled permissive licenses) |

**PyQt6 is GPLv3.** Distributing nix.dictate as source, with PyQt6 installed separately via pip,
is fine under MIT. Anyone who ships a bundle that *contains* PyQt6 (AppImage, Flatpak, installer)
has to meet the GPLv3 for that bundle, or use a commercial PyQt licence.

## Speech model (downloaded on demand, not in this repo)

| Model | License | Attribution |
|---|---|---|
| [flozen1981/parakeet-primeline-onnx](https://huggingface.co/flozen1981/parakeet-primeline-onnx) | CC-BY-4.0 | German fine-tune by primeline |
| [nvidia/parakeet-tdt-0.6b-v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | CC-BY-4.0 | Base model by NVIDIA |

## Optional speaker split (downloaded by hand, not in this repo)

| Model | License | Attribution |
|---|---|---|
| [pyannote segmentation 3.0](https://huggingface.co/pyannote/segmentation-3.0), ONNX export by [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-segmentation-models) | MIT | © 2022 CNRS |
| [3D-Speaker](https://github.com/modelscope/3D-Speaker) ERes2Net base (`speech_eres2net_base_sv_zh-cn_3dspeaker_16k`), ONNX export by k2-fsa/sherpa-onnx | Apache-2.0 | ModelScope / Alibaba 3D-Speaker team |

## Optional text polishing (downloaded on demand from Settings, not in this repo)

| Part | License | Note |
|---|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server` | MIT | pinned release build, run as a child process |
| [Gemma 4](https://huggingface.co/collections/google/gemma-4) GGUF | Apache-2.0 (as stated by the upstream README) | small local model for the "written text" feature |

## External programs (called, not shipped)

`ydotool`, `xdotool`, `ffmpeg`, `notify-send`, `aspell` (word list candidates) are run as separate programs if present on the
system; they are not part of this repository and keep their own licenses.
