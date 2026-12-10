# pdf2tex

Convert math-heavy PDFs (lecture notes, scripts, exercise sheets, papers) into **compilable LaTeX**, including scanned documents with no text layer.

```bash
pdf2tex Dynamics_Notes.pdf -o out/
# → out/Dynamics_Notes/main.tex, figures/, raw.md, report.md
```

Most free PDF converters turn equations into garbled text. pdf2tex runs a local OCR vision model that reads formulas as LaTeX ([Marker](https://github.com/datalab-to/marker) with the [Surya](https://github.com/datalab-to/surya) model on llama.cpp). It cuts out every figure and rebuilds the document as a clean `.tex` file that stays close to the original: same equations and numbering, figures at their original size and position. It also **tells you which pages to double-check**.

## Features

- Formulas come out as real LaTeX (`$...$`, `\[...\]`), not Unicode soup
- Works on scanned PDFs too (OCR)
- Figures and sketches are cut out and placed at their original size and position
- Equation numbers are kept as `\tag{1.4}`
- Headings, lists, tables, emphasis and links are kept
- A **quality report** (`report.md`) lists pages with broken formulas (unbalanced braces, `\left`/`\right` mismatch, OCR repetition loops, near-empty pages)
- Runs fully **locally**, so your documents never leave your machine
- The output compiles with pdflatex, xelatex, lualatex or tectonic

## Install

Requires Python 3.10–3.12 (PyTorch has no wheels for newer versions yet).

```bash
git clone https://github.com/<you>/pdf2tex && cd pdf2tex
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[marker]"
```

Install llama.cpp, which runs the OCR model (Metal on Apple Silicon, CUDA on NVIDIA):

```bash
brew install llama.cpp
```

The first run downloads the models (~3 GB). Speed is about 14 s per page on an Apple M4 Pro.

> Why not Ollama? Ollama can run the same model but strips its special layout tokens, so figures can't be cut out. pdf2tex needs llama.cpp's `llama-server`, and refuses to run without it instead of silently using a weaker OCR.

## Usage

```bash
pdf2tex input.pdf                    # whole document → out/input/
pdf2tex input.pdf -p 1-20,25         # only some pages (1-based)
pdf2tex input.pdf -q fast            # quick draft without the vision model (poor formulas)
pdf2tex input.pdf --compile          # also build the PDF (needs tectonic/latexmk)
pdf2tex out/input/raw.md --from-markdown   # re-run the LaTeX step without OCR
```

Output layout:

```
out/<name>/
├── main.tex      # the LaTeX document
├── figures/      # extracted images
├── raw.md        # raw OCR output (Markdown + math), useful for debugging
└── report.md     # pages/formulas that need a human look
```

## How it works

```
PDF ──► backends.py (Marker: layout + Surya OCR + figure crops)       ──► Markdown with $math$
    ──► markdown_to_latex.py (escaping, structure, \tag{}, brace repair) ──► main.tex
    ──► validate.py (heuristic checks per formula/page)                  ──► report.md
```

Formulas with unbalanced braces are auto-repaired so one bad formula can't break compilation, and every repair is listed in `report.md`. The LaTeX step has no dependencies and is unit-tested, so more backends (Nougat, Mathpix) can be added in `backends.py`.

## Limitations

- **Drawings stay images.** They are never turned back into TikZ.
- The page layout is not copied 1:1. Text that wraps around a figure in the original comes out with the figure above or below it.
- OCR is not perfect. Always check the pages flagged in `report.md`, especially for scanned input.
- Complex layouts (multi-column boxes, margin figures) may come out in a slightly different order.
- Respect copyright: converting lecture notes for personal study is usually fine, but redistributing them usually is not.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Roadmap

- [ ] Web interface: drag & drop a PDF, see page image and LaTeX side by side, fix flagged formulas
- [ ] Optional LLM repair pass for flagged formulas (looks at the page image)
- [ ] Map numbered equations to `\begin{equation}\label{...}`
- [ ] More backends (Nougat, Mathpix API)

## License

MIT
