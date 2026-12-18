#!/usr/bin/env python3
"""Dictate GUI — PyQt6 tray app for voice dictation (Linux, Windows, macOS)."""
import os
import struct
import sys
import threading
import time
from pathlib import Path

# pythonw.exe, which the Windows Start Menu shortcut uses, starts without a
# console: sys.stdout and sys.stderr are None, and anything that prints fails.
# The model downloads did ("'NoneType' object has no attribute 'write'" from
# huggingface_hub's progress bar, issue #20). Send such output nowhere instead.
for _stream in ("stdout", "stderr"):
    if getattr(sys, _stream) is None:
        setattr(sys, _stream, open(os.devnull, "w", encoding="utf-8"))

import numpy as np
from PyQt6.QtCore import QBuffer, QIODevice, Qt, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QCursor, QDesktopServices, QIcon, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QSystemTrayIcon, QTabWidget, QTableWidget, QTableWidgetItem,
    QTextEdit, QToolButton, QVBoxLayout, QWidget, QHeaderView,
)
from PyQt6.QtCore import QSize  # history list (fork)
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem  # history list (fork)
from pynput import keyboard, mouse

import core
import i18n
import live
import pie
import polish
import theme
from i18n import tr

APP_NAME = "nix.dictate"

# Arrow keys choose a pie-menu mode while the hotkey is held.
ARROW_KEYS = {keyboard.Key.up: "up", keyboard.Key.down: "down",
              keyboard.Key.left: "left", keyboard.Key.right: "right"}


class PynputListener:
    """Global hotkey listener on pynput: a keyboard hook plus a mouse hook, so
    the thumb buttons work as hotkeys and any click while the hotkey is held
    cancels the recording, the same as with evdev. Windows uses low-level
    hooks here, macOS the event tap, X11 XRecord."""

    _BUTTONS = {
        getattr(mouse.Button, name): sentinel
        for name, sentinel in (
            ("x1", ("mouse", "x1")),
            ("x2", ("mouse", "x2")),
            ("button8", ("mouse", "x1")),   # X11 names for the same buttons
            ("button9", ("mouse", "x2")),
            ("left", ("mouse", "left")),
            ("right", ("mouse", "right")),
            ("middle", ("mouse", "middle")),
        )
        if getattr(mouse.Button, name, None) is not None
    }

    def __init__(self, on_press, on_release, on_move=None):
        self.track_motion = False        # set while the hotkey is held
        self._kb = keyboard.Listener(on_press=on_press, on_release=on_release)
        self._kb.daemon = True

        def on_click(x, y, button, pressed):
            key = self._BUTTONS.get(button)
            if key is None:
                return
            cb = on_press if pressed else on_release
            cb(key)

        def on_mouse_move(x, y):
            if self.track_motion and on_move:
                on_move("abs", x, y)

        self._mouse = mouse.Listener(on_click=on_click, on_move=on_mouse_move)
        self._mouse.daemon = True

    def start(self):
        self._kb.start()
        self._mouse.start()

    def stop(self):
        for l in (self._kb, self._mouse):
            try:
                l.stop()
            except Exception:
                pass


def _make_listener(on_press, on_release, on_move=None):
    """Linux: prefer evdev (works on Wayland+Xorg), fall back to pynput.
    Windows/macOS: pynput straight away, there is no /dev/input."""
    if core.IS_LINUX:
        try:
            import evdev_listener
            l = evdev_listener.Listener(on_press=on_press, on_release=on_release, on_move=on_move)
            l.start()
            core.log.info("keyboard listener: evdev")
            return l
        except Exception as e:
            core.log.warning("evdev unavailable (%s); falling back to pynput", e)
    l = PynputListener(on_press, on_release, on_move)
    l.start()
    core.log.info("keyboard listener: pynput")
    return l


class SendFlag:
    """One take's "press Enter after the text" mark. The second tap of a double tap sets it on the
    GUI thread while the take is still being transcribed or typed on a worker thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self.enter = False
        self.typed = False

    def request(self):
        """Second tap: returns True if the text is already typed, so Enter must go now."""
        with self._lock:
            self.enter = True
            return self.typed

    def done_typing(self):
        """Text is typed: returns True if Enter was asked for."""
        with self._lock:
            self.typed = True
            return self.enter


ENTER_PAUSE = 0.2  # seconds between the last typed key and Enter, so a terminal takes it as "send"


def type_take(text, app, flag):
    """Type a take on a worker thread, then press Enter if the take was sent by double tap."""
    core.type_text(text, app)
    if flag is not None and flag.done_typing():
        time.sleep(ENTER_PAUSE)
        core.press_enter()
        core.log.info("pressed Enter after the take (double tap)")


class Bridge(QObject):
    hotkey_press = pyqtSignal()
    hotkey_release = pyqtSignal()
    other_press = pyqtSignal()
    transcribed = pyqtSignal(str, str, str, object)   # final text, raw transcript, mode name, SendFlag
    live_done = pyqtSignal(str)               # live take typed in full: the whole text
    polishing = pyqtSignal()
    mode_changed = pyqtSignal(object)         # pie segment index or None
    error = pyqtSignal(str)
    notify = pyqtSignal(str, str, int)   # msg, urgency, timeout_ms
    file_progress = pyqtSignal(str)      # file transcription: short status
    file_done = pyqtSignal(str, str)     # output path, error ("" when fine)


class SettingsDialog(QDialog):
    # Bridge signals for the background download threads.
    _dl_status = pyqtSignal(str)
    _dl_done = pyqtSignal(bool, str)
    _pl_status = pyqtSignal(str)
    _pl_done = pyqtSignal(bool, str)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Dictate — Settings"))
        self.setMinimumWidth(600)
        self.cfg = dict(cfg)

        self.form = QFormLayout()

        # --- UI language ---
        self.lang_box = QComboBox()
        for code, label in i18n.LANGUAGES:
            self.lang_box.addItem(label, code)
        i = self.lang_box.findData(self.cfg.get("ui_language", "auto"))
        self.lang_box.setCurrentIndex(max(i, 0))
        self.form.addRow(tr("Language:"), self.lang_box)

        # --- Appearance (theme.py) ---
        self.theme_box = QComboBox()
        self.theme_box.addItem(tr("Classic"), "classic")
        self.theme_box.addItem(tr("Modern"), "modern")
        i = self.theme_box.findData(self.cfg.get("theme", "classic"))
        self.theme_box.setCurrentIndex(max(i, 0))
        self.form.addRow(tr("Appearance:"), self.theme_box)

        # --- Provider selector ---
        self.provider_box = QComboBox()
        for pid, pdef in core.PROVIDERS.items():
            self.provider_box.addItem(tr(pdef["label"]), pid)
        i = self.provider_box.findData(self.cfg.get("provider", core.DEFAULT_PROVIDER))
        self.provider_box.setCurrentIndex(max(i, 0))
        self.provider_box.currentIndexChanged.connect(self.on_provider_changed)
        self.form.addRow(tr("Provider:"), self.provider_box)

        # --- API key row (hidden when a local provider is selected) ---
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        show_btn = QPushButton(tr("show"))
        show_btn.setCheckable(True)
        show_btn.setMaximumWidth(60)
        show_btn.toggled.connect(
            lambda on: self.api_key_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.api_key_edit)
        row.addWidget(show_btn)
        self.api_key_wrap = QWidget()
        self.api_key_wrap.setLayout(row)
        self.api_key_label = QLabel()
        self.form.addRow(self.api_key_label, self.api_key_wrap)

        # --- Yorik URL row (shown only for the Yorik provider) ---
        self.yorik_url_edit = QLineEdit(self.cfg.get("yorik_url", core.DEFAULT_CONFIG["yorik_url"]))
        self.yorik_url_edit.setPlaceholderText("http://yorik.local:8000")
        self.form.addRow(tr("Yorik URL:"), self.yorik_url_edit)

        # Per-provider key cache — only providers that actually take a key.
        self._keys = {
            pid: self.cfg.get(pdef["key_field"], "")
            for pid, pdef in core.PROVIDERS.items()
            if pdef.get("key_field")
        }

        self.mode_box = QComboBox()
        self.mode_box.addItem(tr("Push-to-talk (hold key)"), "ptt")
        self.mode_box.addItem(tr("Toggle (tap to start, tap to stop, double tap: stop and Enter)"), "toggle")
        i = self.mode_box.findData(self.cfg.get("mode", "ptt"))
        self.mode_box.setCurrentIndex(max(i, 0))
        self.form.addRow(tr("Mode:"), self.mode_box)

        self.key_box = QComboBox()
        for k in core.KEY_MAP:
            if not core.IS_LINUX and k in core.EVDEV_ONLY_KEYS:
                continue
            self.key_box.addItem(k.upper().replace("_", " "), k)
        i = self.key_box.findData(self.cfg.get("key", "f9"))
        self.key_box.setCurrentIndex(max(i, 0))
        self.form.addRow(tr("Hotkey:"), self.key_box)

        self.mic_box = QComboBox()
        self.mic_box.addItem(tr("System default"), "")
        for label, dev in core.list_inputs():
            self.mic_box.addItem(label, dev)
        mic = self.cfg.get("input_device", "")
        i = self.mic_box.findData(mic)
        if i < 0:  # chosen earlier, not plugged in now: keep it, the default is used meanwhile
            self.mic_box.addItem(tr("{name} (not connected)", name=mic), mic)
            i = self.mic_box.count() - 1
        self.mic_box.setCurrentIndex(i)
        self.form.addRow(tr("Microphone:"), self.mic_box)
        self.sounds_box = QCheckBox(tr("Tone when the microphone is ready and when recording stops"))
        self.sounds_box.setChecked(bool(self.cfg.get("sounds", True)))
        self.sounds_box.setToolTip(tr("The microphone needs a moment to wake up. Speak after the tone,\n"
                                      "then nothing at the start is lost."))
        self.form.addRow("", self.sounds_box)
        self.live_box = QCheckBox(tr("Type along while speaking (at each pause)"))
        self.live_box.setChecked(bool(self.cfg.get("live_typing", False)))
        self.live_box.setToolTip(tr(
            "At every pause in speech the words so far are recognised and typed, the rest at the stop.\n"
            "Only in toggle mode with the local model, and not while \"written text\" is on.\n"
            "What is typed stays typed; at the pauses punctuation can come out a little differently."))
        self.form.addRow("", self.live_box)

        self.model_box = QComboBox()
        self.form.addRow(tr("Model:"), self.model_box)

        # --- Local-STT panel (shown only when a local provider is selected) ---
        import os as _os
        cpu_max = max(1, _os.cpu_count() or 1)
        self.local_status_label = QLabel()
        self.form.addRow(tr("Local model:"), self.local_status_label)
        self.local_download_btn = QPushButton()
        self.local_download_btn.clicked.connect(self.on_download_model)
        self.form.addRow("", self.local_download_btn)
        self.local_threads_box = QSpinBox()
        self.local_threads_box.setRange(1, cpu_max)
        self.local_threads_box.setValue(int(self.cfg.get("local_stt_num_threads", min(4, cpu_max))))
        self.local_threads_box.setToolTip(tr(
            "sherpa-onnx CPU thread count. 4 = best latency/resource balance on\n"
            "this system; more brings little. Changing this rebuilds the recognizer."
        ))
        self.form.addRow(tr("CPU threads:"), self.local_threads_box)

        self.threshold_box = QDoubleSpinBox()
        self.threshold_box.setRange(0.0, 5.0)
        self.threshold_box.setSingleStep(0.1)
        self.threshold_box.setDecimals(1)
        self.threshold_box.setSuffix(" s")
        self.threshold_box.setValue(float(self.cfg.get("threshold", 0.0)))
        self.threshold_box.setToolTip(tr(
            "Recording starts immediately on press; release sends for transcription.\n"
            "If you release before this duration, the recording is discarded. 0 =\n"
            "always send. Recommended ~2.0s when bound to Ctrl/Alt/Shift so brief\n"
            "taps and shortcuts don't transcribe."
        ))
        self.form.addRow(tr("Min hold to send:"), self.threshold_box)

        self.test_btn = QPushButton(tr("Test API key"))
        self.test_btn.clicked.connect(self.on_test)
        self.form.addRow("", self.test_btn)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        self.hint = QLabel()
        self.hint.setOpenExternalLinks(True)
        self.hint.setStyleSheet("color: #777; padding: 6px 0;")

        page1 = QWidget()
        v1 = QVBoxLayout(page1)
        v1.addLayout(self.form)
        v1.addWidget(self.hint)
        v1.addStretch()

        self.tabs = QTabWidget()
        self.tabs.addTab(page1, tr("Transcription"))
        self.tabs.addTab(self._build_polish_page(), tr("Written text"))

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)

        # Wire the download-worker bridges, then sync UI to current provider.
        self._dl_status.connect(self.local_status_label.setText)
        self._dl_done.connect(self._on_download_done)
        self._pl_status.connect(self.pl_status_label.setText)
        self._pl_done.connect(self._on_polish_download_done)
        self.refresh_model_box(self.cfg.get("model", core.DEFAULT_MODEL))
        self.on_provider_changed()
        self._refresh_polish_status()

    # ------------------------------------------------------------------ polishing
    def _build_polish_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        f = QFormLayout()
        cfg = self.cfg

        self.pl_enabled = QCheckBox(tr("Turn the dictation into written text before typing it"))
        self.pl_enabled.setChecked(bool(cfg.get("polish_enabled", False)))
        self.pl_enabled.toggled.connect(self.on_polish_toggled)
        self.pl_enabled.setToolTip(tr(
            "Optional. A local Gemma 4 model (llama.cpp) removes filler words and\n"
            "false starts, fixes punctuation and spelling, and keeps your wording.\n"
            "If the model is slow or missing, the raw transcript is typed instead."
        ))
        f.addRow(self.pl_enabled)
        self.pl_form = f

        self.pl_backend_box = QComboBox()
        self.pl_backend_box.addItem(tr("Built-in — Dictate downloads llama.cpp and a Gemma 4 model"), "builtin")
        self.pl_backend_box.addItem(tr("A server that is already running (Ollama, LM Studio, llama-server, vLLM …)"), "external")
        i = self.pl_backend_box.findData(cfg.get("polish_backend", "builtin"))
        self.pl_backend_box.setCurrentIndex(max(i, 0))
        self.pl_backend_box.currentIndexChanged.connect(self._refresh_polish_status)
        f.addRow(tr("Model source:"), self.pl_backend_box)

        self.pl_ext_url = QLineEdit(cfg.get("polish_external_url") or core.DEFAULT_CONFIG["polish_external_url"])
        self.pl_ext_url.setPlaceholderText("http://127.0.0.1:11434/v1")
        self.pl_ext_url.setToolTip(tr(
            "Base URL of an OpenAI-compatible server, usually ending in /v1.\n"
            "Ollama: http://127.0.0.1:11434/v1   LM Studio: http://127.0.0.1:1234/v1\n"
            "llama-server: http://127.0.0.1:8080/v1   vLLM: http://host:8000/v1\n"
            "Text leaves this machine only if the URL points to another one."
        ))
        f.addRow(tr("Server URL:"), self.pl_ext_url)
        self.pl_ext_model = QLineEdit(cfg.get("polish_external_model") or "")
        self.pl_ext_model.setPlaceholderText(tr("e.g. gemma4:e2b — leave empty if the server serves one model"))
        f.addRow(tr("Model name:"), self.pl_ext_model)
        self.pl_ext_key = QLineEdit(cfg.get("polish_external_key") or "")
        self.pl_ext_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.pl_ext_key.setPlaceholderText(tr("optional"))
        f.addRow(tr("API key:"), self.pl_ext_key)
        self.pl_ext_test_btn = QPushButton(tr("Test connection"))
        self.pl_ext_test_btn.clicked.connect(self.on_test_external)
        f.addRow("", self.pl_ext_test_btn)

        self.pl_model_box = QComboBox()
        for mid, m in polish.MODELS.items():
            self.pl_model_box.addItem(tr(m["label"]), mid)
        i = self.pl_model_box.findData(cfg.get("polish_model", polish.DEFAULT_MODEL))
        self.pl_model_box.setCurrentIndex(max(i, 0))
        self.pl_model_box.currentIndexChanged.connect(self._refresh_polish_status)
        f.addRow(tr("Model:"), self.pl_model_box)

        self.pl_device_box = QComboBox()
        for did, label in polish.DEVICES:
            self.pl_device_box.addItem(tr(label), did)
        i = self.pl_device_box.findData(cfg.get("polish_device", "auto"))
        self.pl_device_box.setCurrentIndex(max(i, 0))
        self.pl_device_box.currentIndexChanged.connect(self._refresh_polish_status)
        self.pl_device_box.setToolTip(tr(
            "Where llama.cpp runs the model.\n"
            "GPU: much faster, usually well under a second per dictation; the model\n"
            "    stays in VRAM (about 2.5 GB for E2B) while Dictate runs.\n"
            "CPU: works on any machine, but slower — expect a second or more per\n"
            "    dictation and several seconds for a long one, depending on the CPU.\n"
            "    Raise \"Give up after\" accordingly.\n"
            "Auto picks the NVIDIA build when an NVIDIA driver is present, else CPU.\n"
            "Changing this downloads the matching llama.cpp build (CUDA ~1.3 GB,\n"
            "Vulkan ~150 MB, CPU ~30 MB) and restarts the model."
        ))
        f.addRow(tr("Run on:"), self.pl_device_box)

        import os as _os
        self.pl_threads_box = QSpinBox()
        self.pl_threads_box.setRange(1, max(1, _os.cpu_count() or 1))
        self.pl_threads_box.setValue(int(cfg.get("polish_threads", polish.DEFAULT_THREADS)))
        self.pl_threads_box.setToolTip(tr("CPU threads for llama-server. Only matters when running on the CPU."))
        f.addRow(tr("CPU threads:"), self.pl_threads_box)

        self.pl_timeout_box = QDoubleSpinBox()
        self.pl_timeout_box.setRange(1.0, 60.0)
        self.pl_timeout_box.setSingleStep(1.0)
        self.pl_timeout_box.setDecimals(0)
        self.pl_timeout_box.setSuffix(" s")
        self.pl_timeout_box.setValue(float(cfg.get("polish_timeout", polish.DEFAULT_TIMEOUT)))
        self.pl_timeout_box.setToolTip(tr("If the model takes longer than this, the raw transcript is typed."))
        f.addRow(tr("Give up after:"), self.pl_timeout_box)

        self.pl_status_label = QLabel()
        self.pl_status_label.setWordWrap(True)
        f.addRow(tr("Runtime + model:"), self.pl_status_label)
        self.pl_download_btn = QPushButton(tr("Download"))
        self.pl_download_btn.clicked.connect(self.on_download_polish)
        f.addRow("", self.pl_download_btn)
        v.addLayout(f)

        lbl = QLabel(tr("Names and terms — one per line (optional). Fixes words the recognizer spells by sound:"))
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        self.pl_vocab_edit = QPlainTextEdit(cfg.get("polish_vocabulary", "") or "")
        self.pl_vocab_edit.setPlaceholderText("Dirk Winiecki\nParakeet\nllama.cpp")
        self.pl_vocab_edit.setMaximumHeight(70)
        v.addWidget(self.pl_vocab_edit)

        v.addWidget(QLabel(tr("How you write — paste a few of your own texts (optional):")))
        self.pl_style_edit = QPlainTextEdit(cfg.get("polish_style", "") or "")
        self.pl_style_edit.setPlaceholderText(tr("Your own messages, posts or mails. The model matches this voice."))
        self.pl_style_edit.setMaximumHeight(110)
        v.addWidget(self.pl_style_edit)

        lbl = QLabel(tr("Per window — one line each, \"word in window title = instructions\"; \"* = ...\" is the default:"))
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        self.pl_profiles_edit = QPlainTextEdit(self._profiles_to_text(cfg))
        self.pl_profiles_edit.setMaximumHeight(110)
        self.pl_profiles_edit.setToolTip(tr(
            "The word on the left is looked for in the title and program name of the\n"
            "window that will receive the text (case does not matter). The first\n"
            "match wins. On GNOME Wayland the window title is not available, so\n"
            "the default line is used there."
        ))
        v.addWidget(self.pl_profiles_edit)

        lbl = QLabel(tr("Pie menu — hold the hotkey and move the mouse towards a mode (or tap an arrow key). "
                        "One per line, \"Name = instructions\"; empty = no pie menu:"))
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        self.pl_modes_edit = QPlainTextEdit(self._modes_to_text(cfg))
        self.pl_modes_edit.setMaximumHeight(80)
        self.pl_modes_edit.setToolTip(tr(
            "The first mode sits at 12 o'clock, the rest follow clockwise. No\n"
            "movement = plain written text. Only the direction counts, the pointer\n"
            "may leave the circle. Arrow keys pick the nearest segment; with a\n"
            "modifier as hotkey prefer the mouse, since Ctrl+Arrow also reaches\n"
            "the program you are typing into."
        ))
        v.addWidget(self.pl_modes_edit)

        lbl = QLabel(tr("Email signature (optional) — added word for word below the email. "
                        "Leave empty if your mail program adds one:"))
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        self.pl_signature_edit = QPlainTextEdit(cfg.get("polish_signature", "") or "")
        self.pl_signature_edit.setPlaceholderText(tr("Best regards\nYour name"))
        self.pl_signature_edit.setToolTip(tr(
            "Added to every mode with {signature} in its instructions, like the Email mode."
        ))
        self.pl_signature_edit.setMaximumHeight(60)
        v.addWidget(self.pl_signature_edit)
        return page

    @staticmethod
    def _modes_to_text(cfg):
        return "\n".join(f"{m.get('name', '')} = {m.get('instructions', '')}" for m in pie.modes_for(cfg))

    @staticmethod
    def _profiles_to_text(cfg):
        profiles = cfg.get("polish_profiles")
        if profiles is None:
            profiles = polish.DEFAULT_PROFILES
        lines = [f"{p.get('match', '')} = {p.get('instructions', '')}" for p in profiles]
        lines.append("* = " + (cfg.get("polish_default_instructions") or polish.DEFAULT_INSTRUCTIONS))
        return "\n".join(lines)

    def _polish_cfg(self):
        """The polishing part of the config as currently shown in the dialog."""
        profiles, default = [], ""
        for line in self.pl_profiles_edit.toPlainText().splitlines():
            if "=" not in line:
                continue
            m, instr = line.split("=", 1)
            m, instr = m.strip(), instr.strip()
            if m == "*":
                default = instr
            elif m:
                profiles.append({"match": m, "instructions": instr})
        modes = []
        for line in self.pl_modes_edit.toPlainText().splitlines():
            if "=" not in line:
                continue
            name, instr = line.split("=", 1)
            if name.strip():
                modes.append({"name": name.strip(), "instructions": instr.strip()})
        return {
            "ui_language":     self.lang_box.currentData(),
            "polish_modes":    modes,
            "polish_enabled":  self.pl_enabled.isChecked(),
            "polish_backend":  self.pl_backend_box.currentData(),
            "polish_external_url":   self.pl_ext_url.text().strip(),
            "polish_external_model": self.pl_ext_model.text().strip(),
            "polish_external_key":   self.pl_ext_key.text().strip(),
            "polish_model":    self.pl_model_box.currentData(),
            "polish_device":   self.pl_device_box.currentData(),
            "polish_threads":  int(self.pl_threads_box.value()),
            "polish_timeout":  float(self.pl_timeout_box.value()),
            "polish_style":    self.pl_style_edit.toPlainText().strip(),
            "polish_vocabulary": self.pl_vocab_edit.toPlainText().strip(),
            "polish_signature": self.pl_signature_edit.toPlainText().strip(),
            "polish_default_instructions": default,
            "polish_profiles": profiles,
        }

    def on_test_external(self):
        self.pl_ext_test_btn.setEnabled(False)
        self.pl_ext_test_btn.setText(tr("Testing..."))
        QApplication.processEvents()
        ok, msg = polish.test_external(self.pl_ext_url.text(), self.pl_ext_key.text(), self.pl_ext_model.text())
        self.pl_ext_test_btn.setEnabled(True)
        self.pl_ext_test_btn.setText(tr("Test connection"))
        (QMessageBox.information if ok else QMessageBox.warning)(self, APP_NAME, msg)

    def _refresh_polish_status(self):
        ext = self.pl_backend_box.currentData() == "external"
        for w in (self.pl_ext_url, self.pl_ext_model, self.pl_ext_key, self.pl_ext_test_btn):
            self.pl_form.setRowVisible(w, ext)
        for w in (self.pl_model_box, self.pl_device_box, self.pl_threads_box,
                  self.pl_status_label, self.pl_download_btn):
            self.pl_form.setRowVisible(w, not ext)
        if ext:
            return
        if not polish.supported():
            self.pl_status_label.setText(tr("Not available on this platform."))
            self.pl_download_btn.setEnabled(False)
            return
        pc = self._polish_cfg()
        if polish.installed(pc):
            self.pl_status_label.setText(tr("Installed and ready (llama.cpp {build}, {device}).",
                                            build=polish.LLAMA_BUILD, device=polish.resolve_device(pc["polish_device"])))
            self.pl_download_btn.setText(tr("Re-download"))
        else:
            need = polish.download_size_mb(pc)
            free = polish.free_space_mb()
            self.pl_status_label.setText(tr("Not installed. Download is about {need} GB; {free} GB free on disk.",
                                            need=f"{need / 1000:.1f}", free=f"{free / 1000:.1f}"))
            self.pl_download_btn.setText(tr("Download (~{need} GB)", need=f"{need / 1000:.1f}"))
        self.pl_download_btn.setEnabled(True)

    def _ask_model_source(self):
        """Nothing is installed and the user just switched polishing on. Most
        people already run a model somewhere; ask before fetching gigabytes.
        Returns 'external', 'download' or 'cancel'."""
        pc = self._polish_cfg()
        need = polish.download_size_mb(pc) / 1000
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Dictate — written text"))
        box.setText(tr("Written text needs a language model."))
        box.setInformativeText(tr(
            "Do you already run one (Ollama, LM Studio, llama-server, vLLM …)? Then Dictate "
            "only sends requests to it and downloads nothing.\n\n"
            "Otherwise Dictate can download llama.cpp and Gemma 4 (about {need} GB) into "
            "{dir}. Nothing is downloaded until you confirm.",
            need=f"{need:.1f}", dir=polish.RUNTIME_DIR.parent))
        b_ext = box.addButton(tr("Use my running server"), QMessageBox.ButtonRole.AcceptRole)
        b_dl = box.addButton(tr("Download Gemma 4 ({need} GB)", need=f"{need:.1f}"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is b_ext:
            return "external"
        if box.clickedButton() is b_dl:
            return "download"
        return "cancel"

    def on_polish_toggled(self, on):
        if not on or polish.installed(self._polish_cfg()):
            return
        choice = self._ask_model_source()
        if choice == "external":
            self.pl_backend_box.setCurrentIndex(self.pl_backend_box.findData("external"))
            self.pl_ext_url.setFocus()
        elif choice == "download":
            self.pl_backend_box.setCurrentIndex(self.pl_backend_box.findData("builtin"))
            self._start_polish_download()
        else:
            self.pl_enabled.blockSignals(True)
            self.pl_enabled.setChecked(False)
            self.pl_enabled.blockSignals(False)

    def on_download_polish(self):
        pc = self._polish_cfg()
        need = polish.download_size_mb(pc)
        free = polish.free_space_mb()
        if need:
            ok = QMessageBox.question(
                self, tr("Dictate — download"),
                tr("Download about {need} GB (llama.cpp {build} for {device} and {model}) into\n"
                   "{dir}?\n\n{free} GB free on that disk.",
                   need=f"{need / 1000:.1f}", build=polish.LLAMA_BUILD,
                   device=polish.resolve_device(pc["polish_device"]),
                   model=polish.MODELS[pc["polish_model"]]["label"].split(" (")[0],
                   dir=polish.RUNTIME_DIR.parent, free=f"{free / 1000:.1f}"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ok != QMessageBox.StandardButton.Yes:
                return
        self._start_polish_download()

    def _start_polish_download(self):
        self.pl_download_btn.setEnabled(False)
        self.pl_download_btn.setText(tr("Downloading..."))
        self.pl_status_label.setText(tr("Starting download..."))
        pc = self._polish_cfg()
        threading.Thread(target=self._polish_download_worker, args=(pc,), daemon=True).start()

    def _polish_download_worker(self, pc):
        try:
            polish.download_all(pc, progress_cb=lambda m: self._pl_status.emit(m))
            self._pl_done.emit(True, tr("Installed."))
        except Exception as e:
            self._pl_done.emit(False, tr("Download failed: {err}", err=e))

    def _on_polish_download_done(self, ok, msg):
        self.pl_status_label.setText(msg)
        self.pl_download_btn.setEnabled(True)
        self.pl_download_btn.setText(tr("Re-download") if ok else tr("Retry download"))

    def on_provider_changed(self):
        # Persist edits to the previously-shown provider's key (if any) before
        # swapping the display to the newly selected provider.
        prev = getattr(self, "_shown_provider", None)
        if prev is not None and prev in self._keys:
            self._keys[prev] = self.api_key_edit.text().strip()

        pid = self.provider_box.currentData()
        pdef = core.PROVIDERS[pid]
        self._shown_provider = pid
        is_local = pdef.get("is_local", False)

        # HTTP-provider widgets
        if not is_local:
            self.api_key_label.setText(tr("{label} API key:", label=tr(pdef["label"])))
            self.api_key_edit.setText(self._keys.get(pid, ""))
            self.api_key_edit.setPlaceholderText(f"{pdef['key_prefix']}...")

        # Toggle row visibility. QFormLayout.setRowVisible(widget, bool) hides
        # both the field and its label.
        self.form.setRowVisible(self.api_key_wrap, not is_local)
        self.form.setRowVisible(self.yorik_url_edit, pid == "yorik")
        self.form.setRowVisible(self.model_box, not is_local)
        self.form.setRowVisible(self.test_btn, not is_local)
        self.form.setRowVisible(self.local_status_label, is_local)
        self.form.setRowVisible(self.local_download_btn, is_local)
        self.form.setRowVisible(self.local_threads_box, is_local)

        # Hint text at the bottom of the dialog.
        if is_local:
            self.hint.setText(tr(
                "Runs entirely offline on your CPU. Model: parakeet-primeline "
                "(German, ~640 MB, CC-BY-4.0). Attribution: primeline · NVIDIA · "
                "<a href='https://github.com/k2-fsa/sherpa-onnx'>k2-fsa/sherpa-onnx</a>."
            ))
        elif pid == "openai":
            self.hint.setText(tr(
                "OpenAI key: <a href='https://platform.openai.com/api-keys'>platform.openai.com/api-keys</a>."
            ))
        else:
            self.hint.setText(tr(
                "Get a free Groq API key at <a href='https://console.groq.com'>console.groq.com</a>."
            ))

        self.refresh_model_box(pdef["default_model"])
        if is_local:
            self._refresh_local_status()

    def _refresh_local_status(self):
        try:
            import local_stt
            installed = local_stt.model_installed()
        except ImportError:
            self.local_status_label.setText(tr(
                "sherpa-onnx not installed — run: pip install sherpa-onnx huggingface_hub"
            ))
            self.local_download_btn.setEnabled(False)
            self.local_download_btn.setText(tr("Download model (~640 MB)"))
            return
        if installed:
            self.local_status_label.setText(tr("Installed and ready."))
            self.local_download_btn.setEnabled(True)
            self.local_download_btn.setText(tr("Re-download model"))
        else:
            self.local_status_label.setText(tr("Not installed."))
            self.local_download_btn.setEnabled(True)
            self.local_download_btn.setText(tr("Download model (~640 MB)"))

    def on_download_model(self):
        self.local_download_btn.setEnabled(False)
        self.local_download_btn.setText(tr("Downloading..."))
        self.local_status_label.setText(tr("Starting download..."))
        threading.Thread(target=self._download_worker, daemon=True).start()

    def _download_worker(self):
        try:
            import local_stt
            local_stt.download_model(progress_cb=lambda m: self._dl_status.emit(m))
            self._dl_done.emit(True, tr("Installed."))
        except Exception as e:
            self._dl_done.emit(False, tr("Download failed: {err}", err=e))

    def _on_download_done(self, ok, msg):
        self.local_status_label.setText(msg)
        self.local_download_btn.setEnabled(True)
        self.local_download_btn.setText(tr("Re-download model") if ok else tr("Retry download"))

    def refresh_model_box(self, preferred_model):
        pid = self.provider_box.currentData()
        pdef = core.PROVIDERS[pid]
        self.model_box.blockSignals(True)
        self.model_box.clear()
        for label, mid in pdef["models"]:
            self.model_box.addItem(tr(label), mid)
        i = self.model_box.findData(preferred_model)
        if i < 0:
            i = self.model_box.findData(pdef["default_model"])
        self.model_box.setCurrentIndex(max(i, 0))
        self.model_box.blockSignals(False)

    def on_test(self):
        key = self.api_key_edit.text().strip()
        if not key:
            QMessageBox.warning(self, APP_NAME, tr("Enter an API key first."))
            return
        self.test_btn.setEnabled(False)
        self.test_btn.setText(tr("Testing..."))
        QApplication.processEvents()
        ok = core.test_api_key(key, self.provider_box.currentData(),
                               cfg={"yorik_url": self.yorik_url_edit.text().strip()})
        self.test_btn.setEnabled(True)
        self.test_btn.setText(tr("Test API key"))
        if ok:
            QMessageBox.information(self, APP_NAME, tr("API key works."))
        else:
            QMessageBox.warning(self, APP_NAME, tr("API key rejected."))

    def values(self):
        # Sync current field back into the per-provider cache first, but only
        # if the shown provider actually has a key_field (local providers don't).
        pid = self.provider_box.currentData()
        if pid in self._keys:
            self._keys[pid] = self.api_key_edit.text().strip()
        return {
            "provider":              pid,
            "api_key":               self._keys.get("groq", ""),
            "openai_api_key":        self._keys.get("openai", ""),
            "mode":                  self.mode_box.currentData(),
            "theme":                 self.theme_box.currentData(),
            "key":                   self.key_box.currentData(),
            "input_device":          self.mic_box.currentData(),
            "sounds":                self.sounds_box.isChecked(),
            "live_typing":           self.live_box.isChecked(),
            "model":                 self.model_box.currentData(),
            "threshold":             float(self.threshold_box.value()),
            "local_stt_num_threads": int(self.local_threads_box.value()),
            "yorik_url":             self.yorik_url_edit.text().strip() or core.DEFAULT_CONFIG["yorik_url"],
            "yorik_token":           self._keys.get("yorik", ""),
            **self._polish_cfg(),
        }


def _windows_taskbar_is_dark():
    """Windows draws the tray on the taskbar, which follows the *system*
    theme (dark by default). Read it so the icon stays visible."""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 0
    except Exception:
        return True


TRAY_BADGES = {"recording": "#d92d20", "transcribing": "#e9a100", "error": "#d92d20"}
_tray_icons = {}


def make_tray_icon(state="ready"):
    """The microphone; while recording, transcribing or after an error with a coloured dot."""
    if state not in _tray_icons:
        color = "#f0f0f0" if core.IS_WINDOWS and _windows_taskbar_is_dark() else "#2b2b2b"
        badge = TRAY_BADGES.get(state)
        if badge is None:
            _tray_icons[state] = make_mic_icon(color)
        else:
            pix = QPixmap(64, 64)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            _paint_mic(p, color)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(badge))
            p.drawEllipse(38, 36, 26, 26)
            if state == "error":
                p.setBrush(QColor("#ffffff"))
                p.drawRoundedRect(49, 41, 4, 11, 2, 2)
                p.drawEllipse(49, 54, 4, 4)
            p.end()
            _tray_icons[state] = QIcon(pix)
    return _tray_icons[state]


def make_mic_icon(color="#2b2b2b", size=64):
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    _paint_mic(p, color)
    p.end()
    return QIcon(pix)


def _paint_mic(p, color):
    """The microphone on a 64 x 64 grid."""
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(22, 8, 20, 32, 10, 10)
    p.setPen(QColor(color))
    p.setBrush(Qt.GlobalColor.transparent)
    pen = p.pen()
    pen.setWidth(4)
    p.setPen(pen)
    p.drawArc(16, 28, 32, 24, 0, -180 * 16)
    p.drawLine(32, 50, 32, 58)
    p.drawLine(22, 58, 42, 58)


APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _app_icon_pixmap(size):
    """The application icon: a white microphone on a blue rounded square."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    gradient = QLinearGradient(0, 0, 64, 64)
    gradient.setColorAt(0, QColor("#2563eb"))
    gradient.setColorAt(1, QColor("#7c3aed"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawRoundedRect(0, 0, 64, 64, 14, 14)
    p.translate(32, 33)
    p.scale(0.78, 0.78)
    p.translate(-32, -33)
    _paint_mic(p, "#ffffff")
    p.end()
    return pix


def make_app_icon():
    icon = QIcon()
    for size in APP_ICON_SIZES:
        icon.addPixmap(_app_icon_pixmap(size))
    return icon


def write_app_icon(path):
    """Write the application icon as a Windows .ico holding every size, so
    small places get a sharp picture instead of a scaled-down 256 px one."""
    images = []
    for size in APP_ICON_SIZES:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not _app_icon_pixmap(size).save(buf, "PNG"):
            raise RuntimeError(f"could not draw the {size} px icon")
        images.append((size, bytes(buf.data())))
    offset = 6 + 16 * len(images)
    header = struct.pack("<HHH", 0, 1, len(images))
    for size, png in images:
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    with open(path, "wb") as f:
        f.write(header + b"".join(png for _, png in images))


STATUS_STYLES = {
    "ready":        ("#f1f3f5", "#1f2328"),
    "recording":    ("#fde2e2", "#a00000"),
    "transcribing": ("#fff3cc", "#7a5d00"),
    "error":        ("#ffd6d6", "#9a0000"),
}
# Same meaning on a dark system theme: dark tint, light text.
STATUS_STYLES_DARK = {
    "ready":        ("#2b2f36", "#e6e6e6"),
    "recording":    ("#4a1f22", "#ffb4b4"),
    "transcribing": ("#47391a", "#ffe08a"),
    "error":        ("#4a1f22", "#ffb4b4"),
}
HISTORY_SIZE = 8
HISTORY_MIN_H = 170      # px: about four entries, so the list is readable without resizing
HISTORY_CHARS = 140      # an entry shows this much of a take (about two lines), the tooltip all of it
HISTORY_TIME_ROLE = Qt.ItemDataRole.UserRole + 1  # "HH:MM" of a take in the history list


class HistoryDelegate(QStyledItemDelegate):
    """Time in its own column, the take wrapped beside it (hanging indent).
    Every part is drawn by the style, so the classic and modern looks colour it as before:
    the whole row once without text (background, hover, selection), then time and text in
    their own rects on top. Rows without a time (the placeholder) are drawn as usual."""

    def _split(self, opt):
        tw = opt.fontMetrics.horizontalAdvance("00:00") + 22
        r = opt.rect
        return r.adjusted(0, 0, -(r.width() - tw), 0), r.adjusted(tw - 8, 0, 0, 0)

    def paint(self, painter, option, index):
        when = index.data(HISTORY_TIME_ROLE)
        if not when:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QApplication.style()
        text = opt.text
        time_rect, text_rect = self._split(opt)
        for rect, part in ((opt.rect, ""), (time_rect, when), (text_rect, text)):
            o = QStyleOptionViewItem(opt)
            o.rect, o.text = rect, part
            if part:
                o.state &= ~QStyle.StateFlag.State_HasFocus
                o.displayAlignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, o, painter, opt.widget)

    def sizeHint(self, option, index):
        if not index.data(HISTORY_TIME_ROLE):
            return super().sizeHint(option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        if opt.rect.width() <= 0 and opt.widget is not None:
            opt.rect.setWidth(opt.widget.viewport().width())
        full = opt.rect.width()
        _, opt.rect = self._split(opt)
        style = opt.widget.style() if opt.widget else QApplication.style()
        size = style.sizeFromContents(QStyle.ContentsType.CT_ItemViewItem, opt, opt.rect.size(), opt.widget)
        return QSize(full, size.height())
MIN_TOGGLE_TAKE_S = 0.5  # toggle mode: a stop tap sooner than this after the start is ignored
CLIP_PEAK = 32000        # int16 peak this close to the top means the microphone clips
CLIP_HOLD_S = 1.5        # keep the warning that long, so a short peak is still seen
CLIP_COLOR = "#f57c00"  # orange: stands out on the red recording card  # takes kept in the window's history (memory only, never saved)

_KEY_NAMES = {"ctrl_r": "Right Ctrl", "ctrl_l": "Left Ctrl", "ctrl": "Ctrl", "alt_r": "AltGr",
              "alt_l": "Left Alt", "alt": "Alt", "shift": "Shift", "super": "Super",
              "caps_lock": "Caps Lock", "scroll_lock": "Scroll Lock", "pause": "Pause",
              "insert": "Insert", "home": "Home", "end": "End", "page_up": "Page Up",
              "page_down": "Page Down"}


def _wordlist_rules():
    """Number of rules (lines) in the word list, 0 if there is none."""
    try:
        return sum(1 for line in core.WORDLIST_PATH.read_text(encoding="utf-8-sig").splitlines()
                   if line.strip() and not line.startswith("#") and "\t" in line)
    except (OSError, UnicodeDecodeError):
        return 0


def key_name(key):
    """'ctrl_r' -> 'Right Ctrl' (translated), 'f9' -> 'F9'."""
    k = (key or "").lower()
    return tr(_KEY_NAMES[k]) if k in _KEY_NAMES else k.upper()


def app_version():
    try:
        return (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


class FileJobDialog(QDialog):
    """Pick an audio/video file and how to transcribe it (optionally split by speaker)."""

    def __init__(self, parent=None, start_dir=""):
        super().__init__(parent)
        self.setWindowTitle(tr("Transcribe a file"))
        self.path = ""
        self._start_dir = start_dir
        form = QFormLayout(self)
        row = QHBoxLayout()
        self.file_label = QLabel(tr("No file chosen"))
        self.file_label.setWordWrap(True)
        pick = QPushButton(tr("Choose..."))
        pick.clicked.connect(self._pick)
        row.addWidget(self.file_label, 1)
        row.addWidget(pick)
        form.addRow(tr("File:"), row)
        self.split = QCheckBox(tr("Split by speaker (experimental, check the names)"))
        self.split.setChecked(False)
        form.addRow("", self.split)
        self.count = QSpinBox()
        self.count.setRange(0, 10)
        self.count.setValue(2)
        self.count.setSpecialValueText(tr("count them"))
        form.addRow(tr("Speakers:"), self.count)
        self.names = QLineEdit()
        self.names.setPlaceholderText(tr("e.g. Interviewer, Me — in the order they first speak"))
        form.addRow(tr("Names:"), self.names)
        self.split.toggled.connect(self.count.setEnabled)
        self.split.toggled.connect(self.names.setEnabled)
        self.count.setEnabled(False)
        self.names.setEnabled(False)
        self.hint = QLabel(tr("The transcript is saved next to the file. Runs offline; "
                              "an hour of audio takes several minutes."))
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #777;")
        form.addRow(self.hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Transcribe"))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)

    def _pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Choose an audio or video file"), self._start_dir,
            tr("Audio and video") + " (*.mp3 *.m4a *.wav *.flac *.ogg *.opus *.aac *.mp4 *.mkv *.webm *.mov);;"
            + tr("All files") + " (*)")
        if path:
            self.path = path
            self.file_label.setText(Path(path).name)
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

    def job(self):
        """(path, speakers or None, names)."""
        return self.path, (self.count.value() if self.split.isChecked() else None), self.names.text()


class WordCandidatesDialog(QDialog):
    """Words in your transcripts that no dictionary knows: add the right spelling to the
    word list, or keep a word as it is so it is not suggested again."""
    MAX_ROWS = 150
    COL_CHECK, COL_COUNT, COL_HEARD, COL_RIGHT, COL_EXAMPLE = range(5)

    def __init__(self, parent=None, targets=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Word list suggestions"))
        self.resize(900, 560)
        self.added = 0
        v = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        v.addWidget(self.summary)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", tr("Count"), tr("Heard"), tr("Right spelling"), tr("Example")])
        self.table.verticalHeader().setVisible(False)
        head = self.table.horizontalHeader()
        for col in (self.COL_CHECK, self.COL_COUNT, self.COL_HEARD, self.COL_RIGHT):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(self.COL_EXAMPLE, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.table, 1)
        hint = QLabel(tr("Tick a row and type the right spelling, then add it. Words that are fine "
                         "as they are: tick and keep them, they will not come up again."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777;")
        v.addWidget(hint)
        row = QHBoxLayout()
        self.add_btn = QPushButton(tr("Add to word list"))
        self.add_btn.clicked.connect(self.add_checked)
        self.ok_btn = QPushButton(tr("Keep as is"))
        self.ok_btn.clicked.connect(self.keep_checked)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(self.add_btn)
        row.addWidget(self.ok_btn)
        row.addStretch(1)
        row.addWidget(close)
        v.addLayout(row)
        self.load(targets)

    def load(self, targets=None):
        import wordlist_candidates as wc
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            nfiles, rows, fixes = wc.scan(targets)
        except RuntimeError as e:
            nfiles, rows, fixes = 0, [], {}
            self.summary.setText(tr("No suggestions: {why}", why=tr(str(e))))
        finally:
            QApplication.restoreOverrideCursor()
        self.table.setRowCount(0)
        for n, w, ex in rows[: self.MAX_ROWS]:
            self._add_row(n, w, fixes.get(w, ""), ex)
        if nfiles:
            self.summary.setText(tr("{files} transcripts, {words} unknown words. Ticked rows have a "
                                    "suggested spelling (ß instead of ss).", files=nfiles, words=len(rows)))
        self.add_btn.setEnabled(self.table.rowCount() > 0)
        self.ok_btn.setEnabled(self.table.rowCount() > 0)

    def _add_row(self, count, heard, right, example):
        r = self.table.rowCount()
        self.table.insertRow(r)
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        check.setCheckState(Qt.CheckState.Checked if right else Qt.CheckState.Unchecked)
        self.table.setItem(r, self.COL_CHECK, check)
        for col, text in ((self.COL_COUNT, str(count)), (self.COL_HEARD, heard), (self.COL_EXAMPLE, example)):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(r, col, item)
        self.table.setItem(r, self.COL_RIGHT, QTableWidgetItem(right))

    def _checked(self):
        return [r for r in range(self.table.rowCount())
                if self.table.item(r, self.COL_CHECK).checkState() == Qt.CheckState.Checked]

    def _text(self, r, col):
        return self.table.item(r, col).text().strip()

    def add_checked(self):
        import wordlist_candidates as wc
        rows = [r for r in self._checked() if self._text(r, self.COL_RIGHT)
                and self._text(r, self.COL_RIGHT) != self._text(r, self.COL_HEARD)]
        n = wc.add_rules([(self._text(r, self.COL_RIGHT), self._text(r, self.COL_HEARD)) for r in rows])
        self.added += n
        self._drop(rows)
        self.summary.setText(tr("{n} added to the word list.", n=n))

    def keep_checked(self):
        import wordlist_candidates as wc
        rows = self._checked()
        n = wc.mark_ok([self._text(r, self.COL_HEARD) for r in rows])
        self._drop(rows)
        self.summary.setText(tr("{n} kept as they are.", n=n))

    def _drop(self, rows):
        for r in sorted(rows, reverse=True):
            self.table.removeRow(r)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(500, 380)
        self.setWindowIcon(make_app_icon())

        self.cfg = core.load_config()
        self.recorder = core.Recorder()
        self.bridge = Bridge()
        self.bridge.hotkey_press.connect(self.on_press)
        self.bridge.hotkey_release.connect(self.on_release)
        self.bridge.other_press.connect(self.on_other_press)
        self.bridge.transcribed.connect(self.on_transcribed)
        self.bridge.live_done.connect(self.on_live_done)
        self._live = None  # live.LiveTake of the take being recorded, in live mode
        self.bridge.polishing.connect(lambda: self.set_status("transcribing", tr("Polishing...")))
        self.bridge.mode_changed.connect(self.on_mode_changed)
        self.bridge.error.connect(self.on_error)
        self.bridge.notify.connect(self.on_notify)
        self.bridge.file_progress.connect(self.on_file_progress)
        self.bridge.file_done.connect(self.on_file_done)
        self._file_job = None
        # Pie menu: the tracker runs on listener threads, the overlay on this one.
        self.tracker = pie.GestureTracker(lambda seg: self.bridge.mode_changed.emit(seg))
        self._pie = None
        self._pie_modes = []
        self._pie_timer = QTimer(self)
        self._pie_timer.setInterval(33)
        self._pie_timer.timeout.connect(self._pie_tick)
        self.key_held = False
        self.combo = False
        self.recording_active = False
        self._take_started = 0.0    # toggle mode: when the current take was started by a tap
        self._mic_waking = False  # recording, but the input has not delivered sound yet
        self._stopped_at = 0.0      # toggle mode: when the last take was stopped by a tap
        self._stopped_flag = None   # its SendFlag, for a second tap right after
        self.listener = None
        self._target_keys = set()
        self._last_other = None

        self.press_time = 0.0

        central = QWidget()
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(12)

        self._dark = self.palette().window().color().lightness() < 128
        muted = "#9aa0a6" if self._dark else "#6a737d"
        self._muted = muted

        header = QHBoxLayout()
        self.logo_label = QLabel()  # modern look only
        self.logo_label.setFixedSize(32, 32)
        self.logo_label.hide()
        header.addWidget(self.logo_label)
        self.title_label = title = QLabel(APP_NAME)
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        header.addWidget(title)
        ver = app_version()
        self.ver_label = None
        if ver:
            self.ver_label = ver_label = QLabel(ver)
            ver_label.setStyleSheet(f"color: {muted}; padding-top: 5px;")
            header.addWidget(ver_label)
        header.addStretch()
        self.words_btn = QToolButton()
        self.words_btn.clicked.connect(self.open_wordlist)
        self.recs_btn = QToolButton()
        self.recs_btn.clicked.connect(self.open_recordings)
        self.file_btn = QToolButton()
        self.file_btn.clicked.connect(self.transcribe_file_dialog)
        self.settings_btn = QPushButton(tr("Settings"))
        self.settings_btn.clicked.connect(lambda: self.open_settings())
        for btn in (self.file_btn, self.words_btn, self.recs_btn):
            btn.setAutoRaise(True)
            header.addWidget(btn)
        header.addWidget(self.settings_btn)
        v.addLayout(header)

        # Status card: what is happening, what to do next, and while recording
        # the elapsed time and a level meter (does the microphone hear anything?).
        self.status_card = QFrame()
        self.status_card.setObjectName("statusCard")
        card = QVBoxLayout(self.status_card)
        card.setContentsMargins(16, 18, 16, 16)
        card.setSpacing(6)
        # One row: status dot and time (modern look only, hidden in classic) around the texts.
        top = QHBoxLayout()
        top.setSpacing(14)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(56, 56)
        self.status_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_dot.hide()
        top.addWidget(self.status_dot)
        self.status_texts = QVBoxLayout()
        self.status_texts.setSpacing(6)
        self.status_label = QLabel(tr("Ready"))
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_texts.addWidget(self.status_label)
        self.hint_label = QLabel()
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_texts.addWidget(self.hint_label)
        top.addLayout(self.status_texts, 1)
        self.time_label = QLabel()
        self.time_label.hide()
        top.addWidget(self.time_label)
        card.addLayout(top)
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setTextVisible(False)
        self.level_bar.setFixedHeight(6)
        keep = self.level_bar.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.level_bar.setSizePolicy(keep)
        self.level_bar.setVisible(False)
        card.addWidget(self.level_bar)
        v.addWidget(self.status_card)
        self._rec_started = None
        self._clip_until = 0.0
        self._clip_shown = False
        self._clipped_take = False
        self._level_fg = ""
        self._stop_tone = QTimer(self)  # toggle mode: the stop tone waits out the double tap window
        self._stop_tone.setSingleShot(True)
        self._stop_tone.timeout.connect(lambda: core.play_tone("stop"))
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(100)
        self._rec_timer.timeout.connect(self._rec_tick)

        # Settings at a glance, in words instead of config values.
        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet(f"color: {muted}; padding: 0 2px;")
        v.addWidget(self.info_label)

        last_head = QHBoxLayout()
        self.last_label = QLabel(tr("Last transcription:"))
        self.last_label.setStyleSheet("font-weight: 600;")
        last_head.addWidget(self.last_label)
        last_head.addStretch()
        self.copy_btn = QToolButton()
        self.copy_btn.setAutoRaise(True)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(lambda: self._copy(self._last_text))
        last_head.addWidget(self.copy_btn)
        v.addLayout(last_head)
        self._last_text = ""
        self.last = QTextEdit()
        self.last.setReadOnly(True)
        self.last.setMaximumHeight(96)
        border = "#3c4043" if self._dark else "#d0d7de"
        self.last.setStyleSheet(
            f"QTextEdit {{ background: palette(base); border: 1px solid {border}; border-radius: 8px; padding: 4px; }}"
        )
        v.addWidget(self.last)

        # History of this session's takes (memory only): click copies a take again.
        self.history_label = QLabel()
        self.history_label.setStyleSheet("font-weight: 600;")
        v.addWidget(self.history_label)
        self.history = QListWidget()
        self.history.setStyleSheet(
            f"QListWidget {{ background: palette(base); border: 1px solid {border}; border-radius: 8px; padding: 2px; }}"
            f"QListWidget::item {{ padding: 4px 6px; }}"
        )
        # Long takes wrap (two lines at most, the rest in the tooltip) instead of scrolling
        # sideways: a click used to scroll the text out of sight.
        self.history.setWordWrap(True)
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history.setAutoScroll(False)
        self.history.setMinimumHeight(HISTORY_MIN_H)
        self.history.setItemDelegate(HistoryDelegate(self.history))
        self.history.itemClicked.connect(lambda it: self._copy(it.data(Qt.ItemDataRole.UserRole)))
        v.addWidget(self.history, 1)
        self._history_placeholder()
        self._load_history()
        self._retranslate_main()

        self.tray = None
        self._told_tray = False  # the "still running in the tray" hint comes once
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(make_tray_icon(), self)
            self.tray.setToolTip(APP_NAME)
            menu = QMenu()
            self.a_show = a_show = QAction(tr("Show window"), self)
            a_show.triggered.connect(self.show_window)
            self.a_polish = QAction(tr("Written text (polish)"), self)
            self.a_polish.setCheckable(True)
            self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
            self.a_polish.toggled.connect(self.on_toggle_polish)
            self.a_quit = a_quit = QAction(tr("Quit"), self)
            a_quit.triggered.connect(QApplication.quit)
            a_words = QAction(tr("Edit word list"), self)
            a_words.triggered.connect(self.open_wordlist)
            a_recs = QAction(tr("Open recordings"), self)
            a_recs.triggered.connect(self.open_recordings)
            self.a_file = QAction(tr("Transcribe a file..."), self)
            self.a_file.triggered.connect(self.transcribe_file_dialog)
            self.a_suggest = QAction(tr("Word list suggestions..."), self)
            self.a_suggest.triggered.connect(self.word_suggestions)
            menu.addAction(a_show)
            menu.addAction(self.a_polish)
            menu.addSeparator()
            menu.addAction(a_words)
            menu.addAction(self.a_suggest)
            menu.addAction(a_recs)
            menu.addAction(self.a_file)
            menu.addSeparator()
            menu.addAction(a_quit)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self.on_tray)
            self.tray.show()
            if not core.IS_LINUX:
                # No notify-send here: desktop notifications come from the
                # tray icon. Worker threads call core.notify, the signal
                # hops onto the GUI thread.
                core.set_notifier(lambda m, u, t: self.bridge.notify.emit(m, u, t))

        self._theme = "classic"
        self.apply_theme()
        self.update_info()
        self.start_listener()
        self._preload_local_if_needed()
        self._start_polish_if_needed()

        if not core.provider_key(self.cfg):
            QTimer.singleShot(250, self.first_run)

    def _start_polish_if_needed(self):
        """Bring llama-server up in the background so the first polish does
        not wait for the model load. No-op when the feature is off."""
        if not self.cfg.get("polish_enabled"):
            polish.stop_server()
            return
        try:
            if polish.get_server(self.cfg) is None:
                self.set_status("error", tr("Polishing is on but not installed — open Settings"))
        except Exception as e:
            core.log.exception("could not start llama-server")
            self.on_error(tr("Polishing: {err}", err=e))

    def on_toggle_polish(self, on):
        if on and not polish.installed(self.cfg):
            # No model yet: let Settings ask whether to use a running server or
            # download one. The tray switch follows whatever gets saved there.
            self.a_polish.blockSignals(True)
            self.a_polish.setChecked(False)
            self.a_polish.blockSignals(False)
            self.show_window()
            self.open_settings(tab=1)
            return
        self.cfg["polish_enabled"] = bool(on)
        core.save_config(self.cfg)
        self.update_info()
        self._start_polish_if_needed()

    def _preload_local_if_needed(self):
        """Kick off the parakeet recognizer load in the background so the first
        real dictation isn't slowed by the ~0.8s model load + warmup."""
        provider = self.cfg.get("provider")
        pdef = core.PROVIDERS.get(provider, {})
        if not pdef.get("is_local"):
            return
        try:
            import local_stt
        except ImportError:
            return
        if not local_stt.model_installed():
            return
        local_stt.set_idle_unload(self.cfg.get("local_stt_idle_unload_min", 10))
        local_stt.preload(int(self.cfg.get("local_stt_num_threads", local_stt.DEFAULT_THREADS)))

    def first_run(self):
        QMessageBox.information(
            self,
            tr("Welcome to Dictate"),
            tr("Open Settings to pick a transcription provider:\n\n"
               "  * Groq (cloud, free tier — console.groq.com)\n"
               "  * OpenAI (cloud — platform.openai.com)\n"
               "  * Local (offline, German, CPU — one-time 640 MB download)"),
        )
        self.open_settings()

    def update_info(self):
        cfg = self.cfg
        prov = core.PROVIDERS.get(cfg.get("provider"), {})
        engine = tr("Local, offline") if prov.get("is_local") else prov.get("label", cfg.get("provider", ""))
        parts = [engine]
        if cfg.get("save_recordings"):
            parts.append(tr("recordings: {fmt}", fmt=(cfg.get("recordings_format") or "flac").upper()))
        rules = _wordlist_rules()
        if rules:
            parts.append(tr("word list: {n}", n=rules))
        if cfg.get("polish_enabled"):
            parts.append(tr("Written text: on"))
        thr = float(cfg.get("threshold", 0.0))
        if thr > 0:
            parts.append(tr("min hold {thr}s", thr=f"{thr:.1f}"))
        if self._theme == "modern" and self._double_tap_on():
            # The double tap in the accent colour, the rest muted.
            import html
            sep = "&nbsp;&nbsp;·&nbsp;&nbsp;"
            accent = theme.tokens(self._dark)["accent"]
            self.info_label.setText(sep.join(html.escape(p) for p in parts) + sep +
                                    f'<span style="color:{accent}; font-weight:600;">'
                                    f'{html.escape(tr("double tap: Enter"))}</span>')
        else:
            self.info_label.setText("  ·  ".join(parts))
        self.info_label.setToolTip(tr("Model: {model}", model=cfg.get("model", "")))
        if not self.recording_active and getattr(self, "_state", "ready") == "ready":
            self._set_hint("ready")

    def _retranslate_main(self):
        self.words_btn.setText(tr("Word list"))
        self.words_btn.setToolTip(tr("Edit word list"))
        self.recs_btn.setText(tr("Recordings"))
        self.recs_btn.setToolTip(tr("Open recordings"))
        self.file_btn.setText(tr("File..."))
        self.file_btn.setToolTip(tr("Transcribe a file (interviews, meetings), optionally by speaker"))
        self.copy_btn.setText(tr("Copy"))
        self.history_label.setText(tr("Earlier in this session:"))
        if self.history.count() == 1 and self.history.item(0).data(Qt.ItemDataRole.UserRole) is None:
            self._history_placeholder()
        theme.style_buttons(self, getattr(self, "_theme", "classic"), self._dark, {
            "file_btn": tr("File..."), "words_btn": tr("Word list"),
            "recs_btn": tr("Recordings"), "settings_btn": tr("Settings")})

    def apply_theme(self):
        """Set the look from cfg["theme"] (theme.py) and redraw what depends on it."""
        self._theme = theme.apply(QApplication.instance(), self.cfg.get("theme", "classic"))
        self._dark = QApplication.palette().window().color().lightness() < 128
        theme.style_main(self, self._theme, self._dark)
        self._retranslate_main()
        self.set_status(getattr(self, "_state", "ready"), self.status_label.text())
        self.update_info()

    def _double_tap_on(self):
        return self.cfg.get("mode") != "ptt" and float(self.cfg.get("double_tap_ms", 400) or 0) > 0

    def _history_placeholder(self):
        self.history.clear()
        it = QListWidgetItem(tr("Earlier takes appear here. Click one to copy it again."))
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        it.setData(Qt.ItemDataRole.UserRole, None)
        self.history.addItem(it)

    def _add_history(self, text, when=None, at_end=False):
        first = self.history.item(0)
        if first is not None and first.data(Qt.ItemDataRole.UserRole) is None:
            self.history.clear()
        one_line = " ".join(text.split())
        short = one_line if len(one_line) <= HISTORY_CHARS else one_line[:HISTORY_CHARS].rsplit(" ", 1)[0] + " …"
        it = QListWidgetItem(short)
        it.setData(HISTORY_TIME_ROLE, when or time.strftime("%H:%M"))
        it.setData(Qt.ItemDataRole.UserRole, text)
        it.setToolTip(tr("Click to copy") + ("\n\n" + one_line if short != one_line else ""))
        if at_end:
            self.history.addItem(it)
        else:
            self.history.insertItem(0, it)
        while self.history.count() > HISTORY_SIZE:
            self.history.takeItem(self.history.count() - 1)

    def _load_history(self):
        """Refill the window after a restart from today's kept transcripts (if takes are kept)."""
        takes = core.todays_transcripts(self.cfg, HISTORY_SIZE + 1)
        if not takes:
            return
        self._last_text = takes[0][1]
        self.last.setPlainText(self._last_text)
        self.copy_btn.setEnabled(True)
        for when, text in takes[1:]:
            self._add_history(text, when, at_end=True)

    def _copy(self, text):
        if not text:
            return
        QApplication.clipboard().setText(text)
        self._flash_hint(tr("Copied to the clipboard"))

    def _flash_hint(self, msg):
        if self.recording_active:
            return
        self.hint_label.setText(msg)
        QTimer.singleShot(2000, lambda: None if self.recording_active else self._set_hint(self._state))

    def _set_hint(self, state):
        key = key_name(self.cfg.get("key"))
        ptt = self.cfg.get("mode") == "ptt"
        if state == "ready":
            msg = tr("Hold {key} and speak", key=key) if ptt else tr("Tap {key} to start dictating", key=key)
        elif state == "transcribing":
            msg = tr("The text appears where your cursor is")
        elif state == "error":
            msg = tr("Details in the log; Settings to change the engine")
        else:
            msg = ""
        self.hint_label.setText(msg)

    def _rec_tick(self):
        if self._rec_started is None:
            return
        secs = int(time.monotonic() - self._rec_started)
        key = key_name(self.cfg.get("key"))
        stop = tr("release {key} to stop", key=key) if self.cfg.get("mode") == "ptt" \
            else tr("tap {key} to stop", key=key)
        if self._mic_waking:
            after = self.recorder.ready_after()
            if after is not None:
                self._mic_waking = False
                core.log.info("microphone delivered sound %.2fs after the start", after)
                if self.cfg.get("sounds", True):
                    core.play_tone("start")
            else:
                stop = tr("Microphone starting… wait for the tone") if self.cfg.get("sounds", True) \
                    else tr("Microphone starting…")
        if self._theme == "modern":
            self.time_label.setText(f"{secs // 60}:{secs % 60:02d}")
            self.hint_label.setText(stop)
        else:
            self.hint_label.setText(f"{secs // 60}:{secs % 60:02d}  ·  {stop}")
        lvl = self.recorder.level()
        # Square-root scale: quiet speech (~1000) still moves the bar visibly.
        self.level_bar.setValue(min(100, int(100 * (lvl / 20000) ** 0.5)))
        now = time.monotonic()
        if lvl >= CLIP_PEAK:
            self._clip_until = now + CLIP_HOLD_S
            self._clipped_take = True
        clipping = now < self._clip_until
        if clipping != self._clip_shown:
            self._clip_shown = clipping
            self._style_level_bar(CLIP_COLOR if clipping else self._level_fg)
        if clipping:
            self.hint_label.setText(self.hint_label.text() + "  ·  " + tr("too loud: turn the microphone down"))

    def retranslate(self):
        """The UI language changed in Settings: redo the main window's texts.
        Dialogs are built fresh each time, so they pick the language up."""
        self.setWindowTitle(APP_NAME)
        self.settings_btn.setText(tr("Settings"))
        self.last_label.setText(tr("Last transcription:"))
        self._retranslate_main()
        if self.tray:
            self.a_show.setText(tr("Show window"))
            self.a_polish.setText(tr("Written text (polish)"))
            self.a_quit.setText(tr("Quit"))
            self.a_file.setText(tr("Transcribe a file..."))
            self.a_suggest.setText(tr("Word list suggestions..."))
        self.set_status("ready", tr("Ready"))
        self.update_info()

    def open_wordlist(self):
        """Open words.tsv in the default editor; create it from the example on first use."""
        path = core.ensure_wordlist()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def word_suggestions(self):
        """Suggest word list entries from the transcripts in the recordings folder."""
        dlg = WordCandidatesDialog(self, [core.recordings_base(self.cfg)])
        dlg.exec()
        if dlg.added:
            self.update_info()

    def open_recordings(self):
        """Open the folder with the kept takes (created if missing)."""
        path = core.recordings_base(self.cfg)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            core.log.exception("could not create recordings dir %s", path)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def transcribe_file_dialog(self):
        if self._file_job:
            self.show_window()
            return
        dlg = FileJobDialog(self, str(core.recordings_base(self.cfg)))
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.path:
            return
        path, speakers, names = dlg.job()
        import transcribe_file
        out = transcribe_file.default_out(Path(path), speakers is not None)
        if out.exists():
            ok = QMessageBox.question(self, APP_NAME, tr("{name} exists. Overwrite?", name=out.name))
            if ok != QMessageBox.StandardButton.Yes:
                return
        self._file_job = (path, out)
        self.file_btn.setEnabled(False)
        if self.tray:
            self.a_file.setEnabled(False)
        threading.Thread(target=self._file_worker, args=(path, out, speakers, names), daemon=True).start()

    def _file_worker(self, path, out, speakers, names):
        try:
            import diarize
            import local_stt
            import transcribe_file
            if not local_stt.model_installed():
                raise RuntimeError(tr("The local model is not installed — Settings, provider Local"))
            if speakers is not None and not diarize.models_installed():
                raise RuntimeError(tr("Speaker models missing in {dir} — see README, 'Who said what'",
                                      dir=diarize.MODEL_DIR))
            rec = local_stt.get_recognizer()
            rec.wait_ready()
            if not rec.is_ready():
                raise RuntimeError(str(rec._load_error))
            core.log.info("file transcription started (%s)", "by speaker" if speakers is not None else "plain")
            t0 = time.monotonic()
            transcribe_file.transcribe_to(rec, Path(path), out, speakers=speakers, names=names,
                                          progress=self.bridge.file_progress.emit)
            core.log.info("file transcription done in %.0fs", time.monotonic() - t0)
            self.bridge.file_done.emit(str(out), "")
        except Exception as e:
            core.log.exception("file transcription failed")
            self.bridge.file_done.emit(str(out), str(e))

    def on_file_progress(self, msg):
        name = Path(self._file_job[0]).name if self._file_job else ""
        if self.tray:
            self.tray.setToolTip(f"{APP_NAME} — {name}: {msg}")
        if not self.recording_active and getattr(self, "_state", "ready") == "ready":
            self.hint_label.setText(f"{name}: {msg}")

    def on_file_done(self, out, err):
        self._file_job = None
        self.file_btn.setEnabled(True)
        if self.tray:
            self.a_file.setEnabled(True)
            self.tray.setToolTip(APP_NAME)
        if err:
            self.on_error(err)
            return
        self._set_hint(getattr(self, "_state", "ready"))
        self.on_notify(tr("Transcript ready: {name}", name=Path(out).name), "normal", 6000)
        QDesktopServices.openUrl(QUrl.fromLocalFile(out))

    def open_settings(self, tab=0):
        dlg = SettingsDialog(self.cfg, self)
        dlg.tabs.setCurrentIndex(tab)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            old_lang = i18n.language()
            old_theme = self.cfg.get("theme", "classic")
            self.cfg.update(dlg.values())
            core.save_config(self.cfg)
            i18n.set_language(self.cfg.get("ui_language", "auto"))
            if i18n.language() != old_lang:
                self.retranslate()
            if self.cfg.get("theme", "classic") != old_theme:
                self.apply_theme()
            self.restart_listener()
            self.update_info()
            self._preload_local_if_needed()
            if hasattr(self, "a_polish"):
                self.a_polish.blockSignals(True)
                self.a_polish.setChecked(bool(self.cfg.get("polish_enabled")))
                self.a_polish.blockSignals(False)
            self._start_polish_if_needed()

    def start_listener(self):
        keys = core.KEY_MAP.get(self.cfg["key"])
        if not keys:
            return
        self._target_keys = set(keys)

        # injected: a key sent by a program, above all our own Ctrl+V when pasting.
        def on_press(k, injected=False):
            if injected:
                return
            try:
                if k in self._target_keys:
                    self.bridge.hotkey_press.emit()
                elif self.tracker.active and k in ARROW_KEYS:
                    # Picks a pie-menu mode instead of cancelling the recording.
                    self.tracker.set_segment(pie.segment_for_arrow(ARROW_KEYS[k], self.tracker.n))
                else:
                    self._last_other = k
                    self.bridge.other_press.emit()
            except Exception:
                pass

        def on_release(k, injected=False):
            if injected:
                return
            try:
                if k in self._target_keys:
                    self.bridge.hotkey_release.emit()
            except Exception:
                pass

        def on_move(kind, a, b):
            if kind == "abs":
                self.tracker.abs_move(a, b)
            else:
                self.tracker.rel_move(a, b)

        self.listener = _make_listener(on_press, on_release, on_move)

    def restart_listener(self):
        if self.listener:
            self.listener.stop()
            self.listener = None
        self.key_held = False
        self.combo = False
        self.recording_active = False
        self.start_listener()

    def on_press(self):
        if self.key_held:
            return
        self.key_held = True
        self.combo = False
        self.press_time = time.monotonic()
        if self.cfg["mode"] == "ptt":
            if self.start_recording():
                self.recording_active = True
                self._pie_start()
        else:
            if self.recording_active and self.press_time - self._take_started < MIN_TOGGLE_TAKE_S:
                # A second tap right after the start (a double tap out of habit) would end a take
                # with no speech in it. Keep recording instead.
                core.log.info("stop tap %.2fs after the start ignored", self.press_time - self._take_started)
            elif self.recording_active:
                self._stopped_flag = self.stop_and_transcribe()
                self._stopped_at = self.press_time
                self.recording_active = False
            elif self._double_tap():
                pass
            elif self.start_recording():
                self.recording_active = True
                self._take_started = self.press_time

    def _double_tap(self):
        """Second tap right after a stop: send the take with Enter instead of starting a new one."""
        window = float(self.cfg.get("double_tap_ms", 400) or 0) / 1000
        flag = self._stopped_flag
        if not window or flag is None or self.press_time - self._stopped_at > window:
            return False
        self._stopped_flag = None
        core.log.info("double tap: Enter after the take")
        if self._stop_tone.isActive():  # own tone: the take goes out with Enter
            self._stop_tone.stop()
            core.play_tone("sent")
        if flag.request():
            threading.Thread(target=core.press_enter, daemon=True).start()
        else:
            self.set_status("transcribing", tr("Transcribing... (then Enter)"))
        return True

    def on_other_press(self):
        if not self.key_held:
            return
        self.combo = True
        # Only abort if this hold started the recording (PTT). In toggle mode
        # a combo while pressing the hotkey shouldn't kill an ongoing session
        # that was started by a previous tap.
        if self.cfg["mode"] == "ptt" and self.recording_active:
            # Offload PipeWire close to keep the GUI thread responsive.
            self._pie_stop()
            self._discard_take()
            self.recording_active = False
            self.set_status("ready", tr("Cancelled (combo)"))
            held = time.monotonic() - self.press_time
            core.log.info("cancelled after %.1fs by %s", held, self._last_other)
            # A shortcut like Ctrl+C cancels within a moment and needs no
            # message; a long hold was a dictation that just got thrown away.
            min_hold = float(self.cfg.get("threshold", 0.0))
            if held >= max(min_hold, 1.0):
                core.notify(tr("Recording cancelled after {held}s — another key or mouse button was pressed", held=f"{held:.0f}"),
                            urgency="critical", timeout_ms=5000)

    def on_release(self):
        self.key_held = False
        mode = self._pie_stop()
        if self.cfg["mode"] != "ptt":
            return
        if not self.recording_active:
            return
        duration = time.monotonic() - self.press_time
        min_hold = float(self.cfg.get("threshold", 0.0))
        if min_hold > 0 and duration < min_hold:
            # Discard branch also blocks on recorder.stop() → freeze. Offload.
            self._discard_take()
            self.recording_active = False
            self.set_status("ready", tr("Discarded (held {dur}s)", dur=f"{duration:.1f}"))
            return
        self.stop_and_transcribe(mode)
        self.recording_active = False

    # ------------------------------------------------------------------ pie menu
    def _pie_start(self):
        """Hotkey went down: start reading the pointer, show the circle."""
        if not self.cfg.get("polish_enabled"):
            return
        modes = pie.modes_for(self.cfg)
        if not modes:
            return
        self._pie_modes = modes
        overlay = pie.use_overlay()
        pos = QCursor.pos() if overlay else None
        self.tracker.start(len(modes), origin=(pos.x(), pos.y()) if pos is not None else None)
        if self.listener is not None:
            self.listener.track_motion = True
        if overlay:
            if self._pie is None:
                self._pie = pie.PieOverlay()
            self._pie.show_at(modes, pos)
            self._pie_timer.start()
        else:
            pie.gnome_osd(tr("Standard"))

    def _pie_stop(self):
        """Hotkey released or recording cancelled. Returns the chosen mode
        dict or None for plain written text."""
        if self.listener is not None:
            self.listener.track_motion = False
        seg = self.tracker.stop() if self.tracker.active else None
        self._pie_timer.stop()
        if self._pie is not None and self._pie.isVisible():
            self._pie.hide()
        if seg is None or seg >= len(self._pie_modes):
            return None
        return self._pie_modes[seg]

    def _pie_tick(self):
        if self._pie is not None and self._pie.isVisible():
            self._pie.set_state(self.tracker.segment, self.tracker.vector())

    def on_mode_changed(self, seg):
        name = self._pie_modes[seg]["name"] if seg is not None and seg < len(self._pie_modes) else tr("Standard")
        if self._pie is not None and self._pie.isVisible():
            self._pie.set_state(seg, self.tracker.vector())
        elif not pie.use_overlay():
            pie.gnome_osd(name)
        self.set_status("recording", tr("Recording... ({name})", name=name) if seg is not None else tr("Recording..."))

    def start_recording(self) -> bool:
        if not core.provider_key(self.cfg):
            self.set_status("error", tr("No API key — open Settings"))
            return False
        if core.screen_locked():
            core.log.info("screen is locked: hotkey does not start a recording")
            return False
        try:
            self.recorder.start(self.cfg.get("input_device", ""))
        except Exception as e:
            core.log.exception("could not open the microphone")
            self.on_error(tr("Microphone: {err}", err=e))
            return False
        self._preload_local_if_needed()  # unloaded while idle: load it again while the user speaks
        self._live = self._start_live() if self._live_on() else None
        self.set_status("recording", tr("Recording..."))
        return True

    def _live_on(self):
        """Live typing needs a tapped hotkey (a held one, e.g. Ctrl, would turn the typed letters
        into shortcuts), the offline model (no request per pause) and no polish (it needs the
        whole text)."""
        if not self.cfg.get("live_typing"):
            return False
        local = core.PROVIDERS.get(self.cfg.get("provider"), {}).get("is_local")
        if self.cfg.get("mode") == "ptt" or not local or self.cfg.get("polish_enabled"):
            core.log.info("live typing is on but needs toggle mode, the offline model and no polish: whole take")
            return False
        return True

    def _start_live(self):
        frames = self.recorder.frames()  # empty at first, filled by the recorder as it records
        if frames is None:
            return None
        app = polish.active_window()[0] if core.IS_WINDOWS else ""
        return live.LiveTake(frames, self._recognize_piece,
                             lambda text, wait: core.type_text(text, app, wait=wait), core.SAMPLE_RATE,
                             prepare=core.strip_startup_pin, held=lambda: self.key_held,
                             log=core.log).start()

    def _recognize_piece(self, audio):
        """Live mode: recognise one piece on the LiveTake's thread, corrected by the word list."""
        t0 = time.monotonic()
        text = core.transcribe(audio, self.cfg)
        core.log.info("transcribed %.1fs live piece, %d chars in %.1fs",
                      len(audio) / core.SAMPLE_RATE, len(text or ""), time.monotonic() - t0)
        return core.apply_wordlist(text)

    def stop_and_transcribe(self, mode=None):
        # recorder.stop() can block for hundreds of ms on PipeWire close,
        # which freezes the GUI ("main on_release doesn't return"). Move the
        # whole pipeline (stop + transcribe) onto a worker thread and update
        # status immediately from the main thread instead.
        if self.cfg.get("sounds", True):
            if self._double_tap_on():
                # A second tap may still follow (Enter): the tone waits for it, so the first
                # tap does not sound like the end while the user is still tapping.
                self._stop_tone.start(int(float(self.cfg.get("double_tap_ms", 400))))
            else:
                core.play_tone("stop")
        self.set_status("transcribing", tr("Transcribing..."))
        # Detach here, on the GUI thread: the take now belongs to the worker,
        # so pressing the hotkey again right away starts a fresh recording
        # instead of being swallowed by the worker's delayed stop.
        take = self.recorder.detach()
        live_take, self._live = self._live, None
        # The window that has the focus now is the one that gets the text.
        ctx = polish.active_window() if self.cfg.get("polish_enabled") else ("", "")
        flag = SendFlag()
        if live_take is not None:
            threading.Thread(target=self._live_worker, args=(take, live_take, flag), daemon=True).start()
        else:
            threading.Thread(target=self._stop_and_transcribe_worker, args=(take, ctx, mode, flag), daemon=True).start()
        return flag

    def _discard_take(self):
        take = self.recorder.detach()
        if self._live is not None:
            self._live.cancel()  # what is typed stays, nothing more follows
            self._live = None
        threading.Thread(target=core.Recorder.finish, args=(take,), daemon=True).start()

    def _live_worker(self, take, live_take, flag):
        """Live mode after the stop: the pieces are typed already, recognise the rest."""
        time.sleep(0.25)  # trailing buffer, as in the whole-take worker
        audio = core.Recorder.finish(take)
        if audio is None:
            live_take.cancel()
            core.log.warning("no audio captured (mic delivered no frames)")
            self.bridge.error.emit(tr("No audio captured — check the microphone"))
            return
        secs = len(audio) / core.SAMPLE_RATE
        peak = int(np.abs(audio).max())
        saved = core.save_recording(audio, self.cfg)
        if saved:
            core.log.info("saved recording %s", saved)
        try:
            rest = live_take.finish(audio)
        except Exception as e:
            core.log.exception("transcribe failed: %.1fs audio, peak %d", secs, peak)
            self.bridge.error.emit(str(e))
            return
        text = live_take.text(rest)
        core.log.info("transcribed %.1fs audio live in %d pieces, peak %d, %d chars",
                      secs, len(live_take.pieces) + bool(rest), peak, len(text))
        core.save_transcript(saved, text, self.cfg)
        if not text:
            why = tr("microphone was silent") if peak < 300 else tr("no speech recognised")
            if peak >= 300:
                core.keep_failed_audio(audio)
            self.bridge.error.emit(tr("Nothing transcribed ({secs}s) — {why}", secs=f"{secs:.0f}", why=why))
            return
        # The rest joins the typed pieces with a space; typed here, through the same hotkey gate.
        typed = " " + rest if rest and live_take.pieces else rest
        if self.cfg.get("append_space", True) and not flag.enter:
            typed += " "
        live_take.type_gated(typed)
        if flag.done_typing() and live_take.keys_up():
            time.sleep(ENTER_PAUSE)
            core.press_enter()
            core.log.info("pressed Enter after the take (double tap)")
        self.bridge.live_done.emit(text)

    def _stop_and_transcribe_worker(self, take, ctx=("", ""), mode=None, flag=None):
        # Short trailing buffer: PipeWire has ~50-100ms input latency and
        # people typically finish the last syllable *after* they release the
        # hotkey. Without this the last word tends to get clipped.
        time.sleep(0.25)
        audio = core.Recorder.finish(take)
        if audio is None:
            core.log.warning("no audio captured (mic delivered no frames)")
            self.bridge.error.emit(tr("No audio captured — check the microphone"))
            return
        secs = len(audio) / core.SAMPLE_RATE
        peak = int(np.abs(audio).max())
        saved = core.save_recording(audio, self.cfg)
        if saved:
            core.log.info("saved recording %s", saved)
        t0 = time.monotonic()
        try:
            text = core.transcribe(audio, self.cfg)
        except Exception as e:
            core.log.exception("transcribe failed: %.1fs audio, peak %d", secs, peak)
            self.bridge.error.emit(str(e))
            return
        core.log.info("transcribed %.1fs audio, peak %d, %d chars in %.1fs",
                      secs, peak, len(text or ""), time.monotonic() - t0)
        text = core.apply_wordlist(text)
        core.save_transcript(saved, text, self.cfg)
        if not text:
            # Peak is out of 32768; a live mic with speech is in the thousands.
            why = tr("microphone was silent") if peak < 300 else tr("no speech recognised")
            if peak >= 300:
                core.keep_failed_audio(audio)
            self.bridge.error.emit(tr("Nothing transcribed ({secs}s) — {why}", secs=f"{secs:.0f}", why=why))
            return
        raw = text
        mode_name = (mode or {}).get("name", "")
        if self.cfg.get("polish_enabled"):
            self.bridge.polishing.emit()
            t1 = time.monotonic()
            try:
                text = polish.polish(self.cfg, raw, *ctx, mode=(mode or {}).get("instructions", ""))
                core.log.info("polished %d -> %d chars in %.1fs (%s%s)", len(raw), len(text),
                              time.monotonic() - t1, ctx[0] or "no window",
                              f", mode {mode_name}" if mode_name else "")
            except Exception as e:
                # Never lose a dictation over the polish: type the raw text.
                core.log.warning("polish skipped after %.1fs: %s", time.monotonic() - t1, e)
                core.notify(tr("Typed as spoken — polishing skipped: {err}", err=str(e)[:120]), urgency="normal", timeout_ms=4000)
                text = raw
        self.bridge.transcribed.emit(text, raw, mode_name, flag)

    def on_live_done(self, text):
        """Live take typed in full (pieces, rest, Enter): show it."""
        self._show_take(text)
        self.set_status("ready", tr("Ready"))

    def on_transcribed(self, text, raw="", mode_name="", flag=None):
        if text:
            # Only Windows chooses by program (paste or keystrokes).
            app = polish.active_window()[0] if core.IS_WINDOWS else ""
            # A trailing space keeps the next take from sticking to this one ("Test.Jetzt").
            # No trailing space when the take goes out with Enter (asked for before the text came).
            space = self.cfg.get("append_space", True) and not text[-1:].isspace() \
                and not (flag is not None and flag.enter)
            typed = text + " " if space else text
            threading.Thread(target=type_take, args=(typed, app, flag), daemon=True).start()
            self._show_take(text, raw, mode_name)
        self.set_status("ready", tr("Ready"))

    def _show_take(self, text, raw="", mode_name=""):
        if raw and raw != text:
            tag = f" [{mode_name}]" if mode_name else ""
            self.last.setPlainText(text + "\n\n" + tr("— as spoken{tag}: {raw}", tag=tag, raw=raw))
        else:
            self.last.setPlainText(text)
        if self._last_text:
            self._add_history(self._last_text)  # the take shown above moves down
        self._last_text = text
        self.copy_btn.setEnabled(True)
        self.update_info()  # the word list may have grown meanwhile

    def on_notify(self, msg, urgency, timeout_ms):
        if not self.tray:
            return
        icon = (QSystemTrayIcon.MessageIcon.Critical if urgency == "critical"
                else QSystemTrayIcon.MessageIcon.Information)
        self.tray.showMessage(APP_NAME, msg, icon, timeout_ms)

    def on_error(self, msg):
        self.set_status("error", tr("Error: {msg}", msg=msg[:80]))
        # The window is usually hidden in the tray, so the status label alone
        # means the dictation fails without anyone noticing.
        threading.Thread(target=core.notify, args=(msg[:200], "critical", 5000), daemon=True).start()

    def _style_level_bar(self, color):
        if self._theme == "modern":
            self.level_bar.setStyleSheet(theme.level_bar_qss(color, getattr(self, "_state", "ready"), self._dark))
            return
        self.level_bar.setStyleSheet(
            f"QProgressBar {{ background: rgba(127,127,127,0.18); border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}"
        )

    def set_status(self, state, msg):
        styles = STATUS_STYLES_DARK if self._dark else STATUS_STYLES
        bg, fg = styles.get(state, styles["ready"])
        changed = state != getattr(self, "_state", None)
        self._state = state
        self.status_label.setText(msg)
        if self._theme == "modern":
            fg = theme.style_status(self, state, self._dark)
        else:
            self.status_label.setStyleSheet(f"font-size: 24px; font-weight: 500; color: {fg}; background: transparent;")
            self.hint_label.setStyleSheet(f"color: {fg}; background: transparent;")
            self.status_card.setStyleSheet(f"QFrame#statusCard {{ background: {bg}; border-radius: 12px; }}")
        self._level_fg = fg
        self._clip_shown = False
        self._style_level_bar(fg)
        if state == "recording":
            if self._rec_started is None:
                self._rec_started = time.monotonic()
                self._mic_waking = True
                self._clip_until = 0.0
                self._clipped_take = False
                self.level_bar.setValue(0)
                self._rec_timer.start()
            self.level_bar.setVisible(True)
            self._rec_tick()
        else:
            if self._rec_started is not None and self._clipped_take:
                core.log.info("take clipped: peak reached %d, the microphone is too loud", CLIP_PEAK)
            self._rec_started = None
            self._rec_timer.stop()
            self.level_bar.setVisible(False)
            self._set_hint(state)
        if self.tray:
            self.tray.setToolTip(f"{APP_NAME} — {msg}")
            if changed:
                self.tray.setIcon(make_tray_icon(state))

    def on_tray(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_window()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.tray is None:
            QApplication.quit()  # no tray: the window is the only way back, closing ends Dictate
            return
        # With a tray icon, closing only hides the window; Quit is in the tray menu.
        event.ignore()
        self.hide()
        if not self._told_tray:
            self._told_tray = True
            self.tray.showMessage(APP_NAME, tr("Still running in the tray. Quit from the tray menu."),
                                  QSystemTrayIcon.MessageIcon.Information, 4000)


_LOCK_FD = None


def acquire_single_instance_lock():
    """Hold an OS file lock for the lifetime of the process. The lock goes
    away with the process, so a crash never leaves a stale lock behind.
    Returns False if another Dictate holds it."""
    global _LOCK_FD
    core.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = core.CONFIG_DIR / "dictate.lock"
    fd = open(lock_path, "w")
    try:
        if core.IS_WINDOWS:
            import msvcrt
            msvcrt.locking(fd.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fd.close()
        return False
    _LOCK_FD = fd
    return True


def _instance_name():
    """Name of the local socket a running Dictate listens on (one per user)."""
    user = os.environ.get("USER") or os.environ.get("USERNAME") or "user"
    return f"nix.dictate-{user}"


def show_running_instance(name=None):
    """Ask a Dictate that is already running to show its window. True if one answered."""
    from PyQt6.QtNetwork import QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(name or _instance_name())
    if not sock.waitForConnected(500):
        return False
    sock.write(b"show\n")
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def listen_for_show(win, name=None):
    """Starting Dictate a second time (menu, search) shows the running one's window."""
    from PyQt6.QtNetwork import QLocalServer
    name = name or _instance_name()
    QLocalServer.removeServer(name)  # left over from a crash; we hold the instance lock
    server = QLocalServer(win)

    def on_connection():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.disconnectFromServer()
            conn.deleteLater()
        win.show_window()

    server.newConnection.connect(on_connection)
    if not server.listen(name):
        core.log.warning("cannot listen on %s: %s", name, server.errorString())
    return server


def main():
    # Let Ctrl+C in the terminal actually kill us — Qt's C++ event loop
    # otherwise never yields to Python's SIGINT handler.
    import signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if core.IS_WINDOWS:
        # Without its own ID the taskbar files Dictate under pythonw.exe and
        # shows the Python icon.
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("winidi.Dictate")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(make_app_icon())
    app.aboutToQuit.connect(polish.stop_server)
    i18n.set_language(core.load_config().get("ui_language", "auto"))
    if not acquire_single_instance_lock():
        if show_running_instance():
            sys.exit(0)
        if core.IS_LINUX:
            core.notify(tr("Dictate is already running"), urgency="low")
        else:
            QMessageBox.information(None, APP_NAME, tr("Dictate is already running."))
        sys.exit(0)
    core.setup_logging()
    core.log.info("started")
    has_tray = QSystemTrayIcon.isSystemTrayAvailable()
    app.setQuitOnLastWindowClosed(not has_tray)
    win = MainWindow()
    win._show_server = listen_for_show(win)
    # --hidden (autostart): start in the tray; without a tray, minimised, since the window is
    # the only way to reach Dictate then.
    if "--hidden" in sys.argv[1:]:
        if win.tray is None:
            win.showMinimized()
        core.log.info("started hidden (%s)", "tray" if win.tray else "minimised, no tray")
    else:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
