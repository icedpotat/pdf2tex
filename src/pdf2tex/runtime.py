"""Checks for the local OCR runtime.

Marker runs the Surya vision model through llama.cpp's `llama-server` (spawned
automatically). Without it Marker silently degrades to a weak OCR model, so
pdf2tex refuses to run instead.
"""
from __future__ import annotations

import platform
import shutil


def llama_server_available() -> bool:
    return bool(shutil.which("llama-server") or shutil.which("nvidia-smi"))


def install_hint() -> str:
    if platform.system() == "Darwin":
        return "brew install llama.cpp"
    return "install llama.cpp (https://github.com/ggml-org/llama.cpp/releases) or use an NVIDIA GPU"
