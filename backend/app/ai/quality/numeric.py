"""Numeric answer verification for numerical MCQs.

The model must return a machine-checkable `calculation` (e.g. "sqrt(3**2 + 4**2)") along
with the answer value and unit. We evaluate it with a restricted AST evaluator (no names
other than whitelisted math functions/constants, no attribute access, no calls to
arbitrary code) and compare it with the number parsed from the correct option.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _deg(fn: Callable[[float], float]) -> Callable[[float], float]:
    return lambda x: fn(math.radians(x))


_FUNCS: dict[str, Callable[..., Any]] = {
    "sqrt": math.sqrt,
    "cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x),
    "abs": abs,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "sind": _deg(math.sin),
    "cosd": _deg(math.cos),
    "tand": _deg(math.tan),
    "asind": lambda x: math.degrees(math.asin(x)),
    "acosd": lambda x: math.degrees(math.acos(x)),
    "atand": lambda x: math.degrees(math.atan(x)),
    "log": math.log,
    "ln": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "radians": math.radians,
    "degrees": math.degrees,
    "round": round,
    "min": min,
    "max": max,
    "pow": pow,
}
_CONSTS = {"pi": math.pi, "e": math.e}
MAX_POWER = 400
MAX_EXPR_LEN = 300


class UnsafeExpression(ValueError):
    pass


def safe_eval(expression: str) -> float:
    expr = (
        expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/").replace("−", "-")
    )
    expr = expr.replace("π", "pi")
    expr = re.sub(r"√\s*(\d+(?:\.\d+)?)", r"sqrt(\1)", expr).replace("√", "sqrt")
    if len(expr) > MAX_EXPR_LEN:
        raise UnsafeExpression("expression too long")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise UnsafeExpression(f"invalid expression: {exc.msg}") from exc

    def visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_POWER:
                raise UnsafeExpression("exponent too large")
            return float(_BIN_OPS[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return float(_UNARY_OPS[type(node.op)](visit(node.operand)))
        if isinstance(node, ast.Name) and node.id in _CONSTS:
            return _CONSTS[node.id]
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _FUNCS
        ):
            if node.keywords or len(node.args) > 3:
                raise UnsafeExpression("unsupported call")
            args = [visit(arg) for arg in node.args]
            return float(_FUNCS[node.func.id](*args))
        raise UnsafeExpression(f"unsupported syntax: {type(node).__name__}")

    try:
        value = visit(tree)
    except (ZeroDivisionError, OverflowError, ValueError) as exc:
        if isinstance(exc, UnsafeExpression):
            raise
        raise UnsafeExpression(f"evaluation failed: {exc}") from exc
    if math.isnan(value) or math.isinf(value):
        raise UnsafeExpression("result is not finite")
    return value


_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_NUMBER = re.compile(
    r"(?P<num>[-+−]?\d+(?:[.,]\d+)?(?:\s*[eE][-+]?\d+)?)"
    r"(?:\s*(?:[x×*]|\\times)\s*10\s*(?:\^|\*\*)?\s*\{?(?P<exp>[-+−]?\d+)\}?)?"
)


@dataclass(frozen=True)
class ParsedQuantity:
    value: float
    unit: str


def parse_quantity(text: str) -> ParsedQuantity | None:
    """Parse '12.5 m/s', '3 × 10^8 m s^-1', '1.2e3 N', '50%', '-4.9 m/s²'."""
    if not text:
        return None
    cleaned = text.strip().translate(_SUPERSCRIPTS).replace("−", "-")
    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", cleaned)  # thousands separators
    # Fractions like 1/2 at the start.
    frac = re.match(r"^\s*([-+]?\d+)\s*/\s*(\d+)\b(.*)$", cleaned)
    if frac and int(frac.group(2)) != 0:
        return ParsedQuantity(int(frac.group(1)) / int(frac.group(2)), _norm_unit(frac.group(3)))
    match = _NUMBER.search(cleaned)
    if not match:
        return None
    try:
        value = float(match.group("num").replace(",", ".").replace(" ", "").replace("−", "-"))
    except ValueError:
        return None
    if match.group("exp"):
        value *= 10 ** int(match.group("exp").replace("−", "-"))
    unit = cleaned[match.end() :]
    if unit.strip().startswith("%"):
        return ParsedQuantity(value, "%")
    return ParsedQuantity(value, _norm_unit(unit))


def _norm_unit(unit: str) -> str:
    """Normalize spacing only. Units are case-sensitive (N vs n, M vs m, mS vs ms)."""
    unit = unit.strip().strip(".,;")
    unit = unit.replace("·", " ").replace("⋅", " ").replace("^", "")
    return re.sub(r"\s+", " ", unit)


def values_close(a: float, b: float, *, rel_tol: float = 0.02, abs_tol: float = 1e-9) -> bool:
    return math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol)


@dataclass(frozen=True)
class NumericCheck:
    status: str  # verified | mismatch | unverifiable
    computed: float | None
    option_value: float | None
    message: str


def verify_numeric_answer(
    calculation: str | None,
    correct_option: str,
    answer_value: float | None = None,
) -> NumericCheck:
    option = parse_quantity(correct_option)
    if option is None:
        return NumericCheck("unverifiable", None, None, "Correct option has no numeric value.")
    computed: float | None = None
    if calculation:
        try:
            computed = safe_eval(calculation)
        except UnsafeExpression as exc:
            return NumericCheck(
                "unverifiable", None, option.value, f"Calculation not checkable: {exc}"
            )
    elif answer_value is not None:
        computed = float(answer_value)
    if computed is None:
        return NumericCheck("unverifiable", None, option.value, "No calculation provided.")
    # Options are usually rounded; allow 2% relative tolerance (or 3 significant figures).
    small_rounded = abs(option.value) < 10 and values_close(computed, option.value, rel_tol=0.05)
    if values_close(computed, option.value) or small_rounded:
        return NumericCheck(
            "verified", computed, option.value, "Calculation matches the correct option."
        )
    return NumericCheck(
        "mismatch",
        computed,
        option.value,
        f"Calculation gives {computed:.6g} but the correct option states {option.value:.6g}.",
    )
