"""Heuristic quality checks on converted output.

OCR models fail in recognisable ways: unbalanced braces, mismatched
\\left/\\right or \\begin/\\end, runaway repetition loops, and near-empty pages.
We flag those with page numbers so a human (or an LLM looking at the page
image) can fix just the broken spots.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .markdown_to_latex import Conversion, MathSpan


@dataclass
class Issue:
    page: int | None
    kind: str
    detail: str
    snippet: str

    def __str__(self) -> str:
        p = f"p.{self.page}" if self.page else "p.?"
        return f"[{p}] {self.kind}: {self.detail} — `{self.snippet[:90]}`"


def _brace_balance(tex: str) -> int:
    tex = re.sub(r"\\[{}]", "", tex)
    depth = 0
    for ch in tex:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return -1
    return depth


def check_math(span: MathSpan) -> list[Issue]:
    t, issues = span.tex, []
    add = lambda kind, detail: issues.append(Issue(span.page, kind, detail, t))
    if span.repaired:
        add("auto-repaired", span.repaired + " (check against the page)")
    if not t.strip():
        add("empty-math", "empty formula")
        return issues
    b = _brace_balance(t)
    if b != 0:
        add("braces", "unbalanced { }" + (" (extra closing)" if b < 0 else f" ({b} unclosed)"))
    left, right = len(re.findall(r"\\left(?![a-zA-Z])", t)), len(re.findall(r"\\right(?![a-zA-Z])", t))
    if left != right:
        add("left-right", f"\\left×{left} vs \\right×{right}")
    begins = re.findall(r"\\begin\{(\w+\*?)\}", t)
    ends = re.findall(r"\\end\{(\w+\*?)\}", t)
    if Counter(begins) != Counter(ends):
        add("environments", f"begin{begins} vs end{ends}")
    if re.search(r"(.{6,}?)\1{4,}", t):
        add("repetition", "repeated pattern (OCR loop?)")
    if not span.display and len(t) > 300:
        add("long-inline", f"{len(t)} chars of inline math")
    if "$" in t:
        add("nested-dollar", "dollar sign inside math")
    return issues


def check_text(conv: Conversion, min_chars_per_page: int = 200) -> list[Issue]:
    issues: list[Issue] = []
    # per-page size (only when the backend paginated)
    if conv.pages:
        chunks = re.split(r"% ===== page (\d+) =====", conv.body)
        for k in range(1, len(chunks) - 1, 2):
            page, text = int(chunks[k]), chunks[k + 1]
            plain = re.sub(r"\\[a-zA-Z]+|[{}\[\]$]", "", text).strip()
            if len(plain) < min_chars_per_page and "includegraphics" not in text:
                issues.append(Issue(page, "sparse-page", f"only {len(plain)} chars extracted", plain[:60]))
    # repeated lines (classic hallucination loop)
    lines = [l.strip() for l in conv.body.splitlines()
             if len(l.strip()) > 40 and not l.strip().startswith(("\\medskip", "\\begin", "\\end", "%"))]
    for line, cnt in Counter(lines).items():
        if cnt >= 4:
            issues.append(Issue(None, "repeated-line", f"appears {cnt}×", line))
    return issues


def validate(conv: Conversion) -> list[Issue]:
    issues = [iss for span in conv.math for iss in check_math(span)]
    for src in conv.missing_images:
        m = re.match(r"_page_(\d+)_", src)
        issues.append(Issue(int(m.group(1)) + 1 if m else None, "missing-figure", "crop was empty or unreadable", src))
    return issues + check_text(conv)


def report_markdown(issues: list[Issue], conv: Conversion, source: str) -> str:
    n_math = len(conv.math)
    bad = {id(i) for i in issues if i.kind not in ("sparse-page", "repeated-line")}  # noqa
    lines = [f"# pdf2tex report — {source}", "",
             f"- Pages: {len(conv.pages) or 'unknown'}",
             f"- Formulas: {n_math} ({sum(s.display for s in conv.math)} display)",
             f"- Figures: {len(conv.images)}",
             f"- Issues: {len(issues)} ({len(bad)} in formulas)", ""]
    if not issues:
        lines.append("No problems detected. 🎉")
    else:
        by_page: dict = {}
        for iss in issues:
            by_page.setdefault(iss.page, []).append(iss)
        lines.append("## Pages to check")
        for page in sorted(by_page, key=lambda p: (p is None, p or 0)):
            lines.append(f"\n### {'page ' + str(page) if page else 'whole document'}")
            lines += [f"- **{i.kind}** — {i.detail}  \n  `{i.snippet[:120]}`" for i in by_page[page]]
    return "\n".join(lines) + "\n"
