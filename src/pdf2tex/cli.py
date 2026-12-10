"""Command line interface: `pdf2tex lecture.pdf -o out/`."""
from __future__ import annotations

import argparse
import re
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

    if args.from_markdown:
        # rebuild in place: next to raw.md and its figures/ folder
        out = args.pdf.parent
    else:
        out = args.out / re.sub(r"[^\w.-]+", "_", args.pdf.stem)
    (out / "figures").mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    if args.from_markdown:
        markdown, images = args.pdf.read_text(encoding="utf-8"), {}
        source = out.name
    else:
        from .backends import BACKENDS
        cached = Path.home().joinpath(".cache", "huggingface", "hub", "models--datalab-to--surya-ocr-2.5-gguf").exists()
        note = "" if cached else " (first run: downloading OCR models, ~3 GB)"
        print(f"→ OCR with {args.backend} ({args.quality}){note}…", file=sys.stderr)
        markdown, images = BACKENDS[args.backend](args.pdf, parse_pages(args.pages), args.quality)
        source = args.pdf.name
        (out / "raw.md").write_text(markdown, encoding="utf-8")  # save OCR first: it's the expensive part
        for fname, img in images.items():
            try:
                if img.width == 0 or img.height == 0:
                    raise ValueError("empty image")
                img.save(out / "figures" / fname)
            except Exception as e:  # one bad crop must not lose the whole run
                print(f"  ! skipped figure {fname}: {e}", file=sys.stderr)

    from PIL import Image  # Pillow ships with Marker
    sizes = {}
    for f in (out / "figures").iterdir():
        try:
            with Image.open(f) as im:
                sizes[f.name] = im.size
        except Exception:
            pass
    conv = convert(markdown, sizes, check_images=True)
    title = args.title or (out.name if args.from_markdown else args.pdf.stem).replace("_", " ")
    (out / "main.tex").write_text(wrap(conv.body, title, source), encoding="utf-8")
    issues = validate(conv)
    (out / "report.md").write_text(report_markdown(issues, conv, source), encoding="utf-8")

    print(f"✓ {out/'main.tex'}  ({len(conv.pages) or '?'} pages, {len(conv.math)} formulas, "
          f"{len(conv.images)} figures, {len(issues)} issues flagged, {time.time()-t0:.0f}s)", file=sys.stderr)
    if issues:
        print(f"  see {out/'report.md'} for pages to check", file=sys.stderr)
    if args.compile:
        from .compile import compile_with_repair
        print("→ compiling (formulas LaTeX rejects get replaced by a red marker)…", file=sys.stderr)
        ok, msg, fixes = compile_with_repair(out / "main.tex")
        print(("✓ " if ok else "✗ ") + msg, file=sys.stderr)
        if fixes:
            with open(out / "report.md", "a", encoding="utf-8") as f:
                f.write("\n## Formulas replaced during compilation\n\n"
                        "Shown in red in main.pdf. Fix them in main.tex, comparing with the original page.\n")
                for x in fixes:
                    f.write(f"\n- page {x.page or '?'}, main.tex line {x.line}: **{x.error}**  \n  `{x.formula[:200]}`")
                f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
