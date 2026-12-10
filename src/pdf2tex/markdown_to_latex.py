"""Convert the Markdown+math produced by OCR backends into LaTeX body text.

The converter is deliberately small and dependency-free. It understands the
subset of Markdown that PDF OCR engines (Marker, Nougat) emit: headings,
paragraphs, emphasis, lists, pipe tables, images, block quotes, code fences,
inline/display math and a few stray HTML tags.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Marker's `paginate_output` separator: "{12}------------------------------------------------"
PAGE_SEP = re.compile(r"^\{(\d+)\}-{10,}\s*$")

_TEXT_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_ESC_RE = re.compile(r"[\\&%$#_{}~^]")

HEADING_CMDS = ["section", "subsection", "subsubsection", "paragraph", "subparagraph", "subparagraph"]


@dataclass
class MathSpan:
    """A math snippet found in the document (used by the validator)."""
    tex: str
    display: bool
    page: int | None
    line: int
    repaired: str = ""   # what auto-repair changed, if anything


@dataclass
class Conversion:
    body: str
    math: list[MathSpan] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)
    image_sizes: dict[str, tuple[int, int]] = field(default_factory=dict)  # pixel size per figure
    image_dpi: int = 192                                                    # Marker's crop resolution
    check_images: bool = False          # if True, figures not in image_sizes are left out
    missing_images: list[str] = field(default_factory=list)


_EQ_NUMBER = re.compile(r"(?:\\q?quad|\\,|\\;|\s)*\(\s*([A-Z]?\s*\d+(?:\s*\.\s*\d+)*\s*[a-z]?)\s*\)\s*$")


def tag_equation_number(tex: str) -> str:
    """'a = b \\quad (1.4)' -> 'a = b \\tag{1.4}' for display math."""
    m = _EQ_NUMBER.search(tex)
    if not m or m.start() == 0:
        return tex
    return tex[:m.start()].rstrip() + " \\tag{" + re.sub(r"\s+", "", m.group(1)) + "}"


def repair_braces(tex: str) -> tuple[str, str]:
    """Make braces balance so one bad formula can't break compilation.

    Drops unmatched '}' and appends missing '}' (ignoring escaped \\{ \\}).
    Returns (tex, description of the change or "").
    """
    out, depth, dropped = [], 0, 0
    i = 0
    while i < len(tex):
        ch = tex[i]
        if ch == "\\" and i + 1 < len(tex):
            out.append(tex[i:i + 2]); i += 2; continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth == 0:
                dropped += 1; i += 1; continue
            depth -= 1
        out.append(ch); i += 1
    if not dropped and not depth:
        return tex, ""
    fixed = "".join(out) + "}" * depth
    what = ", ".join(x for x in (f"added {depth} closing brace(s)" if depth else "",
                                  f"removed {dropped} stray closing brace(s)" if dropped else "") if x)
    return fixed, what


def escape_text(s: str) -> str:
    return _ESC_RE.sub(lambda m: _TEXT_ESCAPES[m.group()], s)


# ---------------------------------------------------------------- inline ----
# Order matters: display $$..$$ before inline $..$; \( \) and \[ \] too.
_INLINE_TOKEN = re.compile(
    r"(?P<dmath>\$\$(?P<dm>.+?)\$\$)"
    r"|(?P<imath>(?<![\\$])\$(?!\s)(?P<im>[^$]+?)(?<![\s\\])\$(?!\$))"
    r"|(?P<pmath>\\\((?P<pm>.+?)\\\))"
    r"|(?P<bmath>\\\[(?P<bm>.+?)\\\])"
    r"|(?P<code>`(?P<cd>[^`]+)`)"
    r"|(?P<img>!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\))"
    r"|(?P<link>\[(?P<lt>[^\]]+)\]\((?P<href>[^)\s]+)\))"
    r"|(?P<html><(?P<tag>/?[a-zA-Z][a-zA-Z0-9]*)(?P<attrs>[^>]*)>)",
    re.S,
)


class _Inline:
    def __init__(self, conv: Conversion, page: int | None, line: int):
        self.conv, self.page, self.line = conv, page, line

    def __call__(self, s: str) -> str:
        out, pos = [], 0
        for m in _INLINE_TOKEN.finditer(s):
            out.append(self._text(s[pos:m.start()]))
            out.append(self._token(m))
            pos = m.end()
        out.append(self._text(s[pos:]))
        res = "".join(out)
        # OCR pads inline math with spaces: "$x$ ," -> "$x$,"  and "( $x$" -> "($x$"
        res = re.sub(r"(?<=\$)[ \t]+(?=[,.;:!?)\]])", "", res)
        res = re.sub(r"(?<=[(\[])[ \t]+(?=\$)", "", res)
        return re.sub(r"[ \t]{2,}", " ", res)

    def _math(self, tex: str, display: bool) -> str:
        tex, fix = repair_braces(tex.strip())
        self.conv.math.append(MathSpan(tex, display, self.page, self.line, fix))
        if display:
            tex = tag_equation_number(tex)
            return f"\\[{tex}\\]"
        return f"${tex}$"

    def _token(self, m: re.Match) -> str:
        if m.group("dmath"):
            return self._math(m.group("dm"), True)
        if m.group("imath"):
            return self._math(m.group("im"), False)
        if m.group("pmath"):
            return self._math(m.group("pm"), False)
        if m.group("bmath"):
            return self._math(m.group("bm"), True)
        if m.group("code"):
            return r"\texttt{" + escape_text(m.group("cd")) + "}"
        if m.group("img"):
            return figure(m.group("src"), m.group("alt"), self.conv)
        if m.group("link"):
            return r"\href{" + m.group("href").replace("%", r"\%").replace("#", r"\#") + "}{" + self._text(m.group("lt")) + "}"
        tag = m.group("tag").lower()
        return {"br": r"\\", "br/": r"\\", "sup": r"\textsuperscript{", "/sup": "}",
                "sub": r"\textsubscript{", "/sub": "}", "b": r"\textbf{", "/b": "}",
                "strong": r"\textbf{", "/strong": "}", "i": r"\emph{", "/i": "}",
                "em": r"\emph{", "/em": "}"}.get(tag, "")  # drop <span>, <a id=..>, etc.

    @staticmethod
    def _text(s: str) -> str:
        if not s:
            return ""
        s = escape_text(s)
        s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"\\textbf{\1}", s)
        s = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"\\emph{\1}", s)
        s = s.replace("...", r"\dots{}")
        return s


def figure(src: str, alt: str, conv: Conversion) -> str:
    if conv.check_images and src not in conv.image_sizes:
        conv.missing_images.append(src)
        return f"% [pdf2tex] figure {src} is missing (empty or unreadable crop)"
    conv.images.append(src)
    cap = f"\n  \\caption*{{{escape_text(alt)}}}" if alt and alt.strip() and not alt.startswith("_page_") else ""
    size = conv.image_sizes.get(src)
    if size:  # reproduce the figure at its size in the original document
        w_in = size[0] / conv.image_dpi
        width = f"width=\\dimexpr{w_in:.2f}in\\relax,"  if w_in < 6.3 else "width=\\linewidth,"
    else:
        width = "width=0.6\\linewidth,"
    return ("\\begin{figure}[H]\n  \\centering\n"
            f"  \\includegraphics[{width}height=0.45\\textheight,keepaspectratio]{{figures/{src}}}{cap}\n"
            "\\end{figure}")


# ----------------------------------------------------------------- blocks ---
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_HR = re.compile(r"^\s*([-*_])\s*(\1\s*){2,}$")


def _split_row(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    # split on | not inside $...$
    cells, buf, in_math = [], [], False
    for ch in row:
        if ch == "$":
            in_math = not in_math
        if ch == "|" and not in_math:
            cells.append("".join(buf).strip()); buf = []
        else:
            buf.append(ch)
    cells.append("".join(buf).strip())
    return cells


def convert(markdown: str, image_sizes: dict[str, tuple[int, int]] | None = None,
            image_dpi: int = 192, check_images: bool = False) -> Conversion:
    conv = Conversion(body="", image_sizes=image_sizes or {}, image_dpi=image_dpi, check_images=check_images)
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    page: int | None = None
    i, n = 0, len(lines)
    para: list[str] = []
    para_line = 0

    def inline(s: str, ln: int) -> str:
        return _Inline(conv, page, ln)(s)

    def flush_para():
        nonlocal para
        if para:
            text = " ".join(p.strip() for p in para)
            out.append(inline(text, para_line) + "\n")
            para = []

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if m := PAGE_SEP.match(stripped):
            flush_para()
            page = int(m.group(1)) + 1  # marker pages are 0-based
            conv.pages.append(page)
            out.append(f"% ===== page {page} =====")
            i += 1; continue

        if not stripped:
            flush_para(); out.append(""); i += 1; continue

        # display math block: $$ on its own line (possibly multi-line)
        if stripped.startswith("$$") and not (stripped.endswith("$$") and len(stripped) > 4):
            flush_para()
            start, buf = i, [stripped[2:]]
            i += 1
            while i < n and "$$" not in lines[i]:
                buf.append(lines[i]); i += 1
            if i < n:
                buf.append(lines[i].split("$$")[0]); i += 1
            tex, fix = repair_braces(tag_equation_number("\n".join(buf).strip()))
            conv.math.append(MathSpan(tex, True, page, start + 1, fix))
            out.append("\\[\n" + tex + "\n\\]"); continue

        if stripped.startswith("```"):
            flush_para()
            i += 1; buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i]); i += 1
            i += 1
            out.append("\\begin{verbatim}\n" + "\n".join(buf) + "\n\\end{verbatim}"); continue

        if m := _HEADING.match(stripped):
            flush_para()
            level = len(m.group(1))
            title = inline(m.group(2), i + 1)
            title = re.sub(r"\\textbf\{(.*)\}$", r"\1", title)  # bold inside headings is noise
            out.append(f"\\{HEADING_CMDS[level - 1]}{{{title}}}")
            i += 1; continue

        if _HR.match(stripped) and not para:
            out.append("\\medskip\\noindent\\rule{\\linewidth}{0.4pt}\\medskip"); i += 1; continue

        # table: header row followed by separator row
        if "|" in stripped and i + 1 < n and _TABLE_SEP.match(lines[i + 1]):
            flush_para()
            header = _split_row(lines[i]); i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_split_row(lines[i])); i += 1
            ncol = max([len(header)] + [len(r) for r in rows])
            fmt = lambda cells: " & ".join(inline(c, i) for c in cells + [""] * (ncol - len(cells))) + r" \\"
            body = "\n".join(fmt(r) for r in rows)
            out.append("\\begin{center}\n\\begin{tabular}{" + "l" * ncol + "}\n\\hline\n"
                       + fmt(header) + "\n\\hline\n" + body + "\n\\hline\n\\end{tabular}\n\\end{center}")
            continue

        if _LIST_ITEM.match(line):
            flush_para()
            stack: list[tuple[int, str]] = []
            while i < n:
                lm = _LIST_ITEM.match(lines[i])
                if not lm:
                    # continuation line of the previous item
                    if lines[i].strip() and lines[i].startswith(" ") and stack:
                        out[-1] += " " + inline(lines[i].strip(), i + 1); i += 1; continue
                    break
                indent = len(lm.group(1).expandtabs(4))
                env = "enumerate" if lm.group(2)[0].isdigit() else "itemize"
                while stack and indent < stack[-1][0]:
                    out.append(f"\\end{{{stack.pop()[1]}}}")
                if not stack or indent > stack[-1][0]:
                    stack.append((indent, env)); out.append(f"\\begin{{{env}}}")
                out.append("  \\item " + inline(lm.group(3), i + 1))
                i += 1
            while stack:
                out.append(f"\\end{{{stack.pop()[1]}}}")
            continue

        if stripped.startswith(">"):
            flush_para()
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip()); i += 1
            out.append("\\begin{quote}\n" + inline(" ".join(buf), i) + "\n\\end{quote}"); continue

        # standalone image line -> float, not inside a paragraph
        if re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", stripped):
            flush_para()
            out.append(inline(stripped, i + 1)); i += 1; continue

        if not para:
            para_line = i + 1
        para.append(line)
        i += 1

    flush_para()
    conv.body = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"
    return conv
