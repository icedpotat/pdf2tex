from pdf2tex.markdown_to_latex import convert, escape_text
from pdf2tex.validate import validate


def body(md: str) -> str:
    return convert(md).body


def test_escape_specials():
    assert escape_text("50% & $5_x #1 {a}") == r"50\% \& \$5\_x \#1 \{a\}"


def test_inline_math_untouched():
    out = body(r"Velocity $\mathbf v = \dot{\mathbf r}$ with 10% error_x")
    assert r"$\mathbf v = \dot{\mathbf r}$" in out
    assert r"10\% error\_x" in out


def test_display_math_block_multiline():
    conv = convert("Text\n\n$$\na = \\ddot r - r\\dot\\varphi^2\n$$\n\nMore")
    assert "\\[\na = \\ddot r - r\\dot\\varphi^2\n\\]" in conv.body
    assert conv.math[0].display


def test_display_math_single_line():
    assert r"\[E = mc^2\]" in body("$$E = mc^2$$")


def test_dollar_amount_not_math():
    out = body("It costs $ 5 and $ 6.")
    assert r"\$" in out


def test_headings_and_emphasis():
    out = body("# Kinetics\n\n## 1.2.1 Newton\n\nThis is **bold** and *it*.")
    assert r"\section{Kinetics}" in out
    assert r"\subsection{1.2.1 Newton}" in out
    assert r"\textbf{bold}" in out and r"\emph{it}" in out


def test_nested_lists():
    out = body("- a\n- b\n  - c\n- d\n\n1. one\n2. two")
    assert out.count(r"\begin{itemize}") == 2
    assert out.count(r"\end{itemize}") == 2
    assert r"\begin{enumerate}" in out


def test_table():
    out = body("| x | $f(x)$ |\n|---|---|\n| 1 | $a|b$ |")
    assert r"\begin{tabular}{ll}" in out
    assert r"1 & $a|b$ \\" in out


def test_image_becomes_figure():
    conv = convert("![](_page_3_Figure_1.jpeg)")
    assert r"\includegraphics" in conv.body and "figures/_page_3_Figure_1.jpeg" in conv.body
    assert conv.images == ["_page_3_Figure_1.jpeg"]


def test_page_separators_tracked():
    conv = convert("{0}" + "-" * 48 + "\n\nhello $x$\n\n{1}" + "-" * 48 + "\n\nworld $y$")
    assert conv.pages == [1, 2]
    assert [m.page for m in conv.math] == [1, 2]


def test_html_spans_dropped_sup_kept():
    out = body('<span id="page-3-0"></span>Note<sup>1</sup>')
    assert "span" not in out
    assert r"Note\textsuperscript{1}" in out


def test_validator_flags_broken_math():
    conv = convert(r"Good $a_{1}$ bad $\frac{a}{b$ and $\left( x$")
    kinds = {i.kind for i in validate(conv)}
    assert "auto-repaired" in kinds and "left-right" in kinds


def test_validator_flags_repetition():
    conv = convert("$$" + "x+y=1, " * 10 + "$$")
    assert any(i.kind == "repetition" for i in validate(conv))


def test_equation_number_becomes_tag():
    from pdf2tex.markdown_to_latex import tag_equation_number
    assert tag_equation_number(r"a = b \quad (1.4)") == r"a = b \tag{1.4}"
    assert tag_equation_number(r"x = 1 \qquad ( 2 . 13 )") == r"x = 1 \tag{2.13}"
    assert tag_equation_number(r"f(x)") == r"f(x)"           # not an equation number
    assert tag_equation_number(r"(1.2)") == r"(1.2)"         # nothing before it
    assert r"\tag{1.5}" in body("$$x_i = r \\cdot e_i \\quad (1.5)$$")


def test_repair_braces():
    from pdf2tex.markdown_to_latex import repair_braces
    assert repair_braces(r"\boxed{a \boxed{b}") == (r"\boxed{a \boxed{b}}", "added 1 closing brace(s)")
    assert repair_braces(r"a}b")[0] == "ab"
    assert repair_braces(r"\{x\}") == (r"\{x\}", "")
    conv = convert(r"$$\frac{a}{b$$")
    assert conv.math[0].tex == r"\frac{a}{b}"
    assert any(i.kind == "auto-repaired" for i in validate(conv))


def test_space_before_punctuation_after_math_removed():
    out = body("length  $l > 0$ , the time ( $t_0$ ), done")
    assert "length $l > 0$, the time ($t_0$), done" in out


def test_missing_figure_left_out_and_reported():
    conv = convert("![](_page_3_Figure_1.jpeg)\n\n![](_page_4_Figure_2.jpeg)",
                   {"_page_3_Figure_1.jpeg": (192, 96)}, check_images=True)
    assert conv.body.count(r"\includegraphics") == 1
    assert "width=\\dimexpr1.00in" in conv.body
    issues = [i for i in validate(conv) if i.kind == "missing-figure"]
    assert issues and issues[0].page == 5
