"""Compile main.tex, neutralising formulas that LaTeX rejects.

OCR occasionally produces math that is syntactically wrong (double subscripts,
stray `&`, unknown commands). Rather than failing the whole document, we
compile, locate the error line, replace the offending formula with a visible
red placeholder showing the raw OCR text, and try again.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

PLACEHOLDER = r"\pdftexbad{%s}"
MACRO = (r"\providecommand{\pdftexbad}[1]{\textcolor{red}{\fbox{\scriptsize\ttfamily formula not compilable: "
         r"\detokenize{#1}}}}")


@dataclass
class Fix:
    line: int
    page: int | None
    error: str
    formula: str


def _engine() -> list[str] | None:
    if shutil.which("tectonic"):
        return ["tectonic", "--keep-logs", "--chatter", "minimal"]
    if shutil.which("pdflatex"):
        return ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error"]
    return None


def _run(cmd: list[str], tex: Path) -> tuple[bool, str]:
    r = subprocess.run(cmd + [tex.name], cwd=tex.parent, capture_output=True, text=True)
    log = r.stdout + r.stderr
    logfile = tex.with_suffix(".log")
    if logfile.exists():
        log += logfile.read_text(errors="replace")
    return r.returncode == 0, log


def _error_location(log: str, name: str) -> tuple[int, str] | None:
    # tectonic: "error: main.tex:12: Double subscript"; pdflatex -file-line-error: "./main.tex:12: ..."
    # (tectonic also prints "warning: main.tex:N: Overfull \hbox" lines, which must be ignored)
    for m in re.finditer(rf"^(error: |\./)?{re.escape(name)}:(\d+):\s*(.*)$", log, re.M):
        if m.group(1) is not None:
            return int(m.group(2)), m.group(3).strip()
    m = re.search(r"^! (.*)$(?:.|\n)*?^l\.(\d+)", log, re.M)
    if m:
        return int(m.group(2)), m.group(1).strip()
    return None


def _page_of(lines: list[str], idx: int) -> int | None:
    for j in range(idx, -1, -1):
        if m := re.match(r"% ===== page (\d+) =====", lines[j]):
            return int(m.group(1))
    return None


_INLINE = re.compile(r"(?<!\\)\$(.+?)(?<!\\)\$")


def _neutralise(lines: list[str], idx: int) -> str | None:
    """Replace the formula at/around line idx (0-based). Returns the removed TeX."""
    # 1. display math \[ ... \] enclosing this line
    start = idx
    while start >= 0:
        if "\\[" in lines[start]:
            break
        if start < idx and "\\]" in lines[start]:  # passed the end of an earlier block: not inside one
            start = -1
            break
        start -= 1
    if start >= 0 and "\\[" in lines[start]:
        end = start
        while end < len(lines) and "\\]" not in lines[end]:
            end += 1
        if start <= idx <= end < len(lines):
            block = "\n".join(lines[start:end + 1])
            m = re.search(r"\\\[(.*?)\\\]", block, re.S)
            if m:
                tex = m.group(1).strip()
                new = block[:m.start()] + "\\begin{center}" + PLACEHOLDER % tex.replace("\n", " ") + "\\end{center}" + block[m.end():]
                lines[start:end + 1] = new.split("\n")
                return tex
    # 2. inline math on this line: neutralise all of them (we can't tell which one failed)
    found = _INLINE.findall(lines[idx])
    if found:
        lines[idx] = _INLINE.sub(lambda m: PLACEHOLDER % m.group(1), lines[idx])
        return " | ".join(found)
    return None


def compile_with_repair(tex: Path, max_fixes: int = 60) -> tuple[bool, str, list[Fix]]:
    cmd = _engine()
    if not cmd:
        return False, "no LaTeX engine found (install tectonic: `brew install tectonic`)", []
    src = tex.read_text(encoding="utf-8")
    if "\\pdftexbad" not in src.split("\\begin{document}")[0]:
        src = src.replace("\\begin{document}", "\\usepackage{xcolor}\n" + MACRO + "\n\\begin{document}", 1)
        tex.write_text(src, encoding="utf-8")
    fixes: list[Fix] = []
    for _ in range(max_fixes + 1):
        ok, log = _run(cmd, tex)
        if ok:
            return True, f"{cmd[0]}: ok" + (f" ({len(fixes)} formula(s) replaced)" if fixes else ""), fixes
        loc = _error_location(log, tex.name)
        if not loc:
            return False, f"{cmd[0]}: failed, see {tex.with_suffix('.log').name}", fixes
        line_no, err = loc
        lines = tex.read_text(encoding="utf-8").split("\n")
        if not (0 < line_no <= len(lines)):
            return False, f"{cmd[0]}: error outside document at line {line_no}: {err}", fixes
        removed = _neutralise(lines, line_no - 1)
        if removed is None:
            return False, f"{cmd[0]}: line {line_no}: {err} (not inside a formula; fix by hand)", fixes
        fixes.append(Fix(line_no, _page_of(lines, line_no - 1), err, removed))
        tex.write_text("\n".join(lines), encoding="utf-8")
    return False, f"{cmd[0]}: gave up after {max_fixes} replaced formulas", fixes
