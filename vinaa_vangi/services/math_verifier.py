"""Symbolic math & numerical verification using SymPy, plus LaTeX conversion helpers
for editable Word OMML equations and PDF inline rendering.
"""

from __future__ import annotations

import base64
import io
import re
from typing import Optional

import latex2mathml.converter
import mathml2omml
import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

from vinaa_vangi.models.question import NumericalSpec, SymbolicCheckResult

TRANSFORMS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)


def _normalize_math_text(expr: str) -> str:
    s = (expr or "").strip()
    s = s.replace("−", "-").replace("×", "*").replace("÷", "/").replace("²", "^2").replace("³", "^3")
    # Convert basic LaTeX commands to SymPy-friendly text
    s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"((\1)/(\2))", s)
    s = re.sub(r"\\sqrt\{([^{}]+)\}", r"sqrt(\1)", s)
    s = s.replace("\\cdot", "*").replace("\\times", "*").replace("\\pi", "pi")
    s = s.replace("$", "").strip()
    return s


def verify_symbolic_answer(
    math_expression: str = "",
    claimed_answer: str = "",
    numerical_spec: Optional[NumericalSpec] = None,
) -> SymbolicCheckResult:
    """Verify mathematical equivalence or numerical formula evaluation using SymPy."""
    # 1. Numerical formula verification
    if numerical_spec and numerical_spec.formula:
        try:
            expr_str = _normalize_math_text(numerical_spec.formula)
            local_syms = {k: sp.Symbol(k) for k in (numerical_spec.variables or {}).keys()}
            expr = parse_expr(expr_str, local_dict=local_syms, transformations=TRANSFORMS)
            subs = {local_syms[k]: v for k, v in (numerical_spec.variables or {}).items()}
            val = float(expr.evalf(subs=subs))
            if numerical_spec.expected_value is not None:
                diff = abs(val - numerical_spec.expected_value)
                tol = numerical_spec.tolerance
                if numerical_spec.tolerance_mode == "percent":
                    tol = abs(numerical_spec.expected_value) * (numerical_spec.tolerance / 100.0)
                ok = diff <= tol
                return SymbolicCheckResult(
                    checked=True,
                    verified=ok,
                    method="sympy_numerical_formula",
                    computed_result=f"{val:.6g} {numerical_spec.unit}".strip(),
                    discrepancy=""
                    if ok
                    else f"Formula evaluates to {val:.6g}, expected {numerical_spec.expected_value} (±{tol:.4g})",
                )
            return SymbolicCheckResult(
                checked=True,
                verified=True,
                method="sympy_numerical_eval",
                computed_result=f"{val:.6g} {numerical_spec.unit}".strip(),
                discrepancy="",
            )
        except Exception as exc:
            return SymbolicCheckResult(
                checked=True,
                verified=False,
                method="sympy_numerical_formula",
                computed_result="",
                discrepancy=f"Could not evaluate numerical formula: {exc}",
            )

    # 2. Symbolic algebraic equivalence or equation check
    expr_raw = (math_expression or "").strip()
    ans_raw = (claimed_answer or "").strip()
    if not expr_raw:
        return SymbolicCheckResult(checked=False, verified=None, method="none")

    try:
        norm_expr = _normalize_math_text(expr_raw)
        if "=" in norm_expr and not ans_raw:
            lhs_s, rhs_s = norm_expr.split("=", 1)
            lhs = parse_expr(lhs_s, transformations=TRANSFORMS)
            rhs = parse_expr(rhs_s, transformations=TRANSFORMS)
            diff = sp.simplify(lhs - rhs)
            if diff == 0:
                return SymbolicCheckResult(
                    checked=True,
                    verified=True,
                    method="sympy_identity",
                    computed_result="Identity verified (LHS - RHS = 0)",
                )
            free = sorted(list((lhs - rhs).free_symbols), key=lambda x: x.name)
            if free:
                sols = sp.solve(sp.Eq(lhs, rhs), free[0])
                return SymbolicCheckResult(
                    checked=True,
                    verified=True,
                    method="sympy_solve",
                    computed_result=f"{free[0]} = {sols}",
                )

        if "=" in norm_expr and ans_raw:
            lhs_s, rhs_s = norm_expr.split("=", 1)
            lhs = parse_expr(lhs_s, transformations=TRANSFORMS)
            rhs = parse_expr(rhs_s, transformations=TRANSFORMS)
            free = sorted(list((lhs - rhs).free_symbols), key=lambda x: x.name)
            if free:
                sols = set(sp.simplify(s) for s in sp.solve(sp.Eq(lhs, rhs), free[0]))
                # Extract numeric/symbolic roots from claimed answer (e.g. "x = 2, 3" or "2, 3")
                ans_clean = _normalize_math_text(ans_raw)
                ans_clean = re.sub(r"^[a-zA-Z]\s*=\s*", "", ans_clean)
                parts = [p.strip() for p in re.split(r"[,;]|and", ans_clean) if p.strip()]
                claimed_set = set()
                for p in parts:
                    try:
                        claimed_set.add(sp.simplify(parse_expr(p, transformations=TRANSFORMS)))
                    except Exception:
                        pass
                if claimed_set:
                    ok = claimed_set == sols
                    return SymbolicCheckResult(
                        checked=True,
                        verified=ok,
                        method="sympy_equation_roots",
                        computed_result=f"Roots: {sorted([str(s) for s in sols])}",
                        discrepancy=""
                        if ok
                        else f"SymPy solved {sorted([str(s) for s in sols])}, claimed {sorted([str(s) for s in claimed_set])}",
                    )

        # Expression simplification check against claimed answer
        parsed_expr = parse_expr(norm_expr, transformations=TRANSFORMS)
        simplified = sp.simplify(parsed_expr)
        if ans_raw:
            ans_norm = _normalize_math_text(ans_raw)
            # Strip leading variable prefix like "coeff = " or "value: "
            if ":" in ans_norm:
                ans_norm = ans_norm.split(":", 1)[1].strip()
            try:
                parsed_ans = parse_expr(ans_norm, transformations=TRANSFORMS)
                diff = sp.simplify(simplified - parsed_ans)
                ok = diff == 0
                return SymbolicCheckResult(
                    checked=True,
                    verified=ok,
                    method="sympy_simplify_compare",
                    computed_result=str(simplified),
                    discrepancy="" if ok else f"SymPy simplified expression to {simplified}, claimed {parsed_ans}",
                )
            except Exception:
                return SymbolicCheckResult(
                    checked=True,
                    verified=None,
                    method="sympy_simplify",
                    computed_result=str(simplified),
                    discrepancy="Claimed answer text could not be parsed symbolically; manual check advised.",
                )

        return SymbolicCheckResult(
            checked=True,
            verified=True,
            method="sympy_simplify",
            computed_result=str(simplified),
        )
    except Exception as exc:
        return SymbolicCheckResult(
            checked=True,
            verified=None,
            method="sympy_parse",
            computed_result="",
            discrepancy=f"Symbolic parser could not verify expression: {exc}",
        )


def latex_to_omml_xml(latex: str) -> str:
    """Convert a LaTeX math string to Word Office Math Markup Language (OMML)."""
    clean = latex.strip().strip("$")
    mml = latex2mathml.converter.convert(clean)
    return mathml2omml.convert(mml)


def latex_to_png_data_uri(latex: str, fontsize: int = 11) -> str:
    """Render LaTeX math expression to a crisp transparent PNG data URI for PDF export."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    clean = latex.strip().strip("$")
    fig = plt.figure(figsize=(0.05, 0.05))
    fig.text(0, 0, f"${clean}$", fontsize=fontsize, color="#050505")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220, bbox_inches="tight", pad_inches=0.02, transparent=True)
    plt.close(fig)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"
