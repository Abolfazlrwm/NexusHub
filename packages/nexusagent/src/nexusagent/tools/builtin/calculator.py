"""Calculator tool with a safe, AST-based expression evaluator.

The model-controlled expression is parsed with :mod:`ast` and evaluated
against an explicit whitelist of operators, functions and constants —
``eval``/``exec`` are never used, attribute access is structurally
impossible, and anything outside the whitelist fails with a message the
model can correct from.
"""

from __future__ import annotations

import ast
import math
from collections.abc import Callable
from typing import Any, ClassVar

from ...exceptions import ToolExecutionError
from ..base import Tool

_MAX_EXPRESSION_LENGTH = 500
_MAX_EXPONENT = 10_000
# Integer results are capped at roughly 6,000 decimal digits. Python's big
# integers are exact, so without a cap a short expression such as
# ``(9**9999)**999`` burns many seconds of CPU inside the event loop before
# the display limit is even reached.
_MAX_INT_BITS = 20_000


def _format_number(value: int | float) -> str:
    """Render integers without a trailing ``.0``."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


class CalculatorTool(Tool):
    """Evaluate arithmetic expressions with whitelisted math functions."""

    name = "calculator"
    description = (
        "Evaluate a mathematical expression. Supports +, -, *, /, //, %, **, "
        "parentheses, unary minus, the functions abs, round, min, max, pow, "
        "sqrt, exp, log, log2, log10, sin, cos, tan, floor, ceil, and "
        "the constants pi, e, tau."
    )
    parameters: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "The arithmetic expression to evaluate, e.g. 'sqrt(16) + 2**8'.",
            },
        },
        "required": ["expression"],
    }

    _FUNCTIONS: ClassVar[dict[str, Callable[..., int | float]]] = {
        "abs": abs,
        "round": round,
        "min": min,
        "max": max,
        "pow": pow,
        "sqrt": math.sqrt,
        "exp": math.exp,
        "log": math.log,
        "log2": math.log2,
        "log10": math.log10,
        "sin": math.sin,
        "cos": math.cos,
        "tan": math.tan,
        "floor": math.floor,
        "ceil": math.ceil,
    }
    _CONSTANTS: ClassVar[dict[str, float]] = {
        "pi": math.pi,
        "e": math.e,
        "tau": math.tau,
    }

    async def execute(self, **kwargs: Any) -> str:
        expression = str(kwargs.get("expression") or "").strip()
        if not expression:
            raise ToolExecutionError(
                "calculator requires a non empty 'expression' argument", tool=self.name
            )
        if len(expression) > _MAX_EXPRESSION_LENGTH:
            raise ToolExecutionError(
                f"expression longer than {_MAX_EXPRESSION_LENGTH} characters", tool=self.name
            )

        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ToolExecutionError(f"invalid expression: {exc.msg}", tool=self.name) from exc

        try:
            value = self._evaluate(tree.body)
        except ToolExecutionError:
            raise
        except ZeroDivisionError as exc:
            raise ToolExecutionError("division by zero", tool=self.name) from exc
        except (ArithmeticError, ValueError, TypeError) as exc:
            raise ToolExecutionError(
                f"cannot evaluate expression: {exc}", tool=self.name
            ) from exc

        try:
            return _format_number(value)
        except ValueError as exc:
            # Python 3.11+ refuses to stringify ints above ~4300 digits.
            raise ToolExecutionError(
                "the result is too large to display; simplify the expression",
                tool=self.name,
            ) from exc

    # -- safe AST walker ------------------------------------------------------

    def _evaluate(self, node: ast.expr) -> int | float:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ToolExecutionError(
                    "only numeric literals are allowed", tool=self.name
                )
            return node.value

        if isinstance(node, ast.Name):
            if node.id in self._CONSTANTS:
                return self._CONSTANTS[node.id]
            raise ToolExecutionError(
                f"'{node.id}' is not an allowed constant", tool=self.name
            )

        if isinstance(node, ast.BinOp):
            left = self._evaluate(node.left)
            right = self._evaluate(node.right)
            return self._check_size(self._apply_operator(node.op, left, right))

        if isinstance(node, ast.UnaryOp):
            operand = self._evaluate(node.operand)
            if isinstance(node.op, ast.USub):
                return -operand
            if isinstance(node.op, ast.UAdd):
                return +operand
            raise ToolExecutionError("unsupported unary operator", tool=self.name)

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in self._FUNCTIONS:
                raise ToolExecutionError(
                    "only whitelisted math functions may be called", tool=self.name
                )
            if node.keywords:
                raise ToolExecutionError(
                    "keyword arguments are not supported", tool=self.name
                )
            arguments = [self._evaluate(arg) for arg in node.args]
            if node.func.id == "pow":
                if len(arguments) != 2:
                    raise ToolExecutionError("pow takes exactly two arguments", tool=self.name)
                return self._apply_pow(arguments[0], arguments[1])
            return self._check_size(self._FUNCTIONS[node.func.id](*arguments))

        if isinstance(node, ast.JoinedStr):
            raise ToolExecutionError(
                "string formatting is not supported; use numbers only", tool=self.name
            )

        raise ToolExecutionError(
            f"unsupported syntax: {type(node).__name__}", tool=self.name
        )

    def _apply_operator(
        self, op: ast.operator, left: int | float, right: int | float
    ) -> int | float:
        if isinstance(op, ast.Add):
            return left + right
        if isinstance(op, ast.Sub):
            return left - right
        if isinstance(op, ast.Mult):
            return left * right
        if isinstance(op, ast.Div):
            return left / right
        if isinstance(op, ast.FloorDiv):
            return left // right
        if isinstance(op, ast.Mod):
            return left % right
        if isinstance(op, ast.Pow):
            return self._apply_pow(left, right)
        raise ToolExecutionError("unsupported binary operator", tool=self.name)

    def _apply_pow(self, base: int | float, exponent: int | float) -> int | float:
        """Exponentiation shared by the ``**`` operator and ``pow()``."""
        if abs(exponent) > _MAX_EXPONENT:
            raise ToolExecutionError(
                f"exponent magnitude above {_MAX_EXPONENT} is not allowed",
                tool=self.name,
            )
        # Estimate the size of an exact integer result *before* computing it.
        if (
            isinstance(base, int)
            and isinstance(exponent, int)
            and exponent > 0
            and (abs(base).bit_length() - 1) * exponent > _MAX_INT_BITS
        ):
            raise self._too_large()
        return base**exponent

    def _check_size(self, value: int | float) -> int | float:
        """Reject integer intermediates that grow past the size cap."""
        if isinstance(value, int) and value.bit_length() > _MAX_INT_BITS:
            raise self._too_large()
        return value

    def _too_large(self) -> ToolExecutionError:
        return ToolExecutionError(
            "the result is too large to display; simplify the expression",
            tool=self.name,
        )
