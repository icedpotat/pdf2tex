"""Command line interface: `pdf2tex lecture.pdf -o out/`."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .markdown_to_latex import convert
from .template import wrap
from .validate import report_markdown, validate


def parse_pages(spec: str | None) -> list[int] | None:
    """'1-10,15' (1-based, inclusive) -> [0..9, 14] (0-based)."""
    if not spec:
        return None
    pages: list[int] = []
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        lo, hi = int(a), int(b or a)
        if lo < 1 or hi < lo:
            raise argparse.ArgumentTypeError(f"bad page range: {part}")
        pages.extend(range(lo - 1, hi))
    return sorted(set(pages))


def compile_tex(tex: Path) -> tuple[bool, str]:
    engine = next((e for e in ("tectonic", "latexmk", "pdflatex") if shutil.which(e)), None)
    if not engine:
        return False, "no LaTeX engine found (install tectonic or MacTeX to use --compile)"
    cmd = {"tectonic": ["tectonic", "--keep-logs", tex.name],
           "latexmk": ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", tex.name],
           "pdflatex": ["pdflatex", "-interaction=nonstopmode", tex.name]}[engine]
    r = subprocess.run(cmd, cwd=tex.parent, capture_output=True, text=True)
    log = r.stdout + r.stderr
    errors = re.findall(r"^! .*$|^error: .*$", log, re.M)
    return r.returncode == 0, f"{engine}: " + ("ok" if r.returncode == 0 else "\n".join(errors[:20]) or log[-2000:])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pdf2tex", description="Convert (math-heavy) PDFs to LaTeX.")
    ap.add_argument("pdf", type=Path, nargs="?", help="input PDF (or a .md file with --from-markdown)")
    ap.add_argument("-o", "--out", type=Path, default=Path("out"), help="output directory (default: out/)")
    ap.add_argument("-p", "--pages", help="pages to convert, 1-based, e.g. '1-20,25'")
    ap.add_argument("--title", help="document title (default: file name)")
    ap.add_argument("-q", "--quality", default="accurate", choices=["accurate", "balanced", "fast"],
                    help="accurate: vision model on every page (best formulas, ~25 s/page); "
                         "balanced: faster, weaker inline math; fast: seconds/page, poor math")
    ap.add_argument("--backend", default="marker", choices=["marker"])
    ap.add_argument("--from-markdown", action="store_true", help="skip OCR; convert an existing Marker .md file")
    ap.add_argument("--compile", action="store_true", help="try compiling main.tex afterwards")
    ap.add_argument("--version", action="version", version=f"pdf2tex {__version__}")
    args = ap.parse_args(argv)
    if not args.pdf:
        ap.print_help(); return 2
    if not args.pdf.exists():
        ap.error(f"{args.pdf} not found")

    name = re.sub(r"[^\w.-]+", "_", args.pdf.stem)
    out = args.out / name
    (out / "figures").mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    if args.from_markdown:
        markdown, images = args.pdf.read_text(encoding="utf-8"), {}
    else:
        from .backends import BACKENDS
        cached = Path.home().joinpath(".cache", "huggingface", "hub", "models--datalab-to--surya-ocr-2.5-gguf").exists()
        note = "" if cached else " (first run: downloading OCR models, ~3 GB)"
        print(f"→ OCR with {args.backend} ({args.quality}){note}…", file=sys.stderr)
        markdown, images = BACKENDS[args.backend](args.pdf, parse_pages(args.pages), args.quality)
    (out / "raw.md").write_text(markdown, encoding="utf-8")
    for fname, img in images.items():
        img.save(out / "figures" / fname)

    sizes = {}
    from PIL import Image  # noqa: E402 (Pillow ships with Marker)
    for f in (out / "figures").iterdir():
        with Image.open(f) as im:
            sizes[f.name] = im.size
    conv = convert(markdown, sizes)
    (out / "main.tex").write_text(wrap(conv.body, args.title or args.pdf.stem.replace("_", " "), args.pdf.name), encoding="utf-8")
    issues = validate(conv)
    (out / "report.md").write_text(report_markdown(issues, conv, args.pdf.name), encoding="utf-8")

    print(f"✓ {out/'main.tex'}  ({len(conv.pages) or '?'} pages, {len(conv.math)} formulas, "
          f"{len(images)} figures, {len(issues)} issues flagged, {time.time()-t0:.0f}s)", file=sys.stderr)
    if issues:
        print(f"  see {out/'report.md'} for pages to check", file=sys.stderr)
    if args.compile:
        ok, msg = compile_tex(out / "main.tex")
        print(("✓ " if ok else "✗ ") + msg, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
