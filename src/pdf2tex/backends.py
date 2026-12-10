"""OCR backends: turn a PDF into Markdown (with $math$) + images.

Only Marker (+ llama.cpp) is implemented: it does layout analysis, figure
extraction and formula OCR. A backend is any callable returning
`(markdown: str, images: dict[str, PIL.Image])`.
"""
from __future__ import annotations

import sys
from pathlib import Path

# pdf2tex quality level -> Marker mode
QUALITY = {
    "accurate": "accurate",   # full-page Surya VLM OCR on every page (best math, ~20-30 s/page on M-series)
    "balanced": "balanced",   # text layer where clean, VLM for math/tables (faster, misses inline math)
    "fast": "fast",           # small ONNX OCR only (seconds per page, poor formulas)
}


def marker_backend(pdf: Path, pages: list[int] | None = None, quality: str = "accurate", **_):
    """Run Marker (https://github.com/datalab-to/marker) locally. `pages` are 0-based."""
    try:
        from marker.converters.pdf import PdfConverter
        from marker.models import create_model_dict
        from marker.output import text_from_rendered
    except ImportError as e:  # pragma: no cover
        raise SystemExit("Marker is not installed. Run:  pip install 'pdf2tex[marker]'") from e

    from .runtime import install_hint, llama_server_available
    if quality != "fast" and not llama_server_available():
        raise SystemExit("✗ llama-server not found; Marker would silently fall back to poor OCR.\n"
                         f"  Fix: {install_hint()}   (or run with --quality fast)")

    config = {"output_format": "markdown", "paginate_output": True, "mode": QUALITY[quality]}
    if pages:
        config["page_range"] = pages
    models = create_model_dict()
    try:
        rendered = PdfConverter(artifact_dict=models, config=config)(str(pdf))
    finally:
        try:
            from marker.models import shutdown_models
            shutdown_models(models)  # stop the llama-server we may have spawned
        except Exception as e:  # pragma: no cover
            print(f"(warning: could not stop OCR server: {e})", file=sys.stderr)
    markdown, _, images = text_from_rendered(rendered)
    return markdown, images


BACKENDS = {"marker": marker_backend}
