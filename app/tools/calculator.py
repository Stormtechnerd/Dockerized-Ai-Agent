"""Safe calculator: evaluates arithmetic via a whitelisted AST walk (no eval)."""

from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any

from app.tools.base import BaseTool, ToolContext, ToolResult

MAX_EXPRESSION_LENGTH = 300
MAX_RESULT_DIGITS = 5000
MAX_FACTORIAL = 1000
MAX_DEPTH = 50

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _factorial(n: float) -> int:
    if not float(n).is_integer() or n < 0:
        raise CalculationError("factorial() needs a non-negative integer")
    if n > MAX_FACTORIAL:
        raise CalculationError(f"factorial() is limited to n <= {MAX_FACTORIAL}")
    return math.factorial(int(n))


_FUNCTIONS = {
    "sqrt": math.sqrt, "cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x),
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "log": math.log, "log10": math.log10, "log2": math.log2, "ln": math.log,
    "exp": math.exp, "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil,
    "factorial": _factorial, "radians": math.radians, "degrees": math.degrees,
    "min": min, "max": max,
}
_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}


class CalculationError(ValueError):
    pass


def _normalize(expression: str) -> str:
    expr = expression.strip()
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/").replace("−", "-")
    # "15% of 80" -> "(15/100)*80"
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", expr, flags=re.I)
    # "18%" not followed by an operand is a percentage; "10 % 3" stays modulo
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d(.])", r"(\1/100)", expr)
    # thousands separators like 1,000,000 (only when grouped in threes)
    expr = re.sub(r"(?<=\d),(?=\d{3}\b)", "", expr)
    return expr


def _check_pow(base: Any, exp: Any) -> None:
    if isinstance(exp, (int, float)) and abs(exp) > 10000:
        raise CalculationError("exponent too large")
    if isinstance(base, (int, float)) and abs(base) > 1 and isinstance(exp, (int, float)) and exp > 0:
        if exp * math.log10(abs(base)) > MAX_RESULT_DIGITS:
            raise CalculationError("result would be too large")


def _eval(node: ast.AST, depth: int = 0) -> Any:
    if depth > MAX_DEPTH:
        raise CalculationError("expression is nested too deeply")
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        left, right = _eval(node.left, depth + 1), _eval(node.right, depth + 1)
        if isinstance(node.op, ast.Pow):
            _check_pow(left, right)
        return _BINOPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand, depth + 1))
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS:
        if node.keywords:
            raise CalculationError("keyword arguments are not supported")
        args = [_eval(a, depth + 1) for a in node.args]
        return _FUNCTIONS[node.func.id](*args)
    if isinstance(node, ast.Name):
        raise CalculationError(f"unknown name '{node.id}'")
    raise CalculationError("unsupported syntax in expression")


def evaluate(expression: str) -> int | float:
    """Evaluate an arithmetic expression safely. Raises CalculationError."""
    if not expression or not expression.strip():
        raise CalculationError("expression is empty")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalculationError(f"expression longer than {MAX_EXPRESSION_LENGTH} characters")
    expr = _normalize(expression)
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise CalculationError("invalid expression syntax") from exc
    try:
        result = _eval(tree.body)
    except ZeroDivisionError as exc:
        raise CalculationError("division by zero") from exc
    except OverflowError as exc:
        raise CalculationError("numeric overflow") from exc
    except (TypeError, ValueError) as exc:
        if isinstance(exc, CalculationError):
            raise
        raise CalculationError(f"math error: {exc}") from exc
    if isinstance(result, float):
        if math.isnan(result) or math.isinf(result):
            raise CalculationError("result is not a finite number")
        if result.is_integer() and abs(result) < 1e15:
            return int(result)
        return round(result, 12)
    return result


def format_number(value: int | float) -> str:
    if isinstance(value, int):
        return f"{value:,}" if abs(value) < 10**30 else str(value)
    return f"{value:,.10g}" if abs(value) < 1e15 else f"{value:.10g}"


class CalculatorTool(BaseTool):
    name = "calculator"
    label = "Calculator"
    description = (
        "Evaluate a mathematical expression exactly. Supports + - * / // % ** (or ^), "
        "parentheses, 'X% of Y', constants pi/e/tau and functions sqrt, cbrt, sin, cos, tan, "
        "asin, acos, atan, log, ln, log10, log2, exp, abs, round, floor, ceil, factorial, "
        "radians, degrees, min, max. Always use this for arithmetic instead of mental math."
    )
    parameters = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "The expression, e.g. '(1250 * 0.18) + sqrt(144)'.",
            }
        },
        "required": ["expression"],
        "additionalProperties": False,
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:  # noqa: ARG002
        expression = str(args.get("expression", ""))
        try:
            value = evaluate(expression)
        except CalculationError as exc:
            return ToolResult.failure(f"Could not evaluate '{expression[:80]}': {exc}")
        return ToolResult.success(expression=expression, result=value, formatted=format_number(value))

    def summarize(self, result: ToolResult) -> str:
        if result.ok:
            return f"{result.data['expression']} = {result.data['formatted']}"
        return result.error or "failed"
