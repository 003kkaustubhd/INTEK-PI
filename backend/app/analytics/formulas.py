"""Safe, AST-based KPI formula evaluator. NEVER uses eval() or exec().

Allowed syntax:
  * numeric literals (int, float)
  * variables: Actual, Target (case-insensitive)
  * arithmetic: +, -, *, /, % and unary +, -
  * functions: abs(x), min(a, b, ...), max(a, b, ...), round(x[, n])

Any other AST node (attribute access, subscripts, imports, lambdas, comprehensions,
unknown names, excessive complexity) is rejected with UnsafeFormulaError.
"""

from __future__ import annotations

import ast
import math
from dataclasses import dataclass
from typing import Literal

MAX_AST_NODES = 64

ALLOWED_VARS = frozenset({"actual", "target"})
ALLOWED_FUNCS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
}


class UnsafeFormulaError(ValueError):
    """Raised when a formula uses syntax, names, or functions outside the safe whitelist."""


@dataclass(frozen=True)
class FormulaDef:
    key: str
    label: str
    expression: str
    unit: str | None = None
    is_default: bool = False
    enabled: bool = True


DEFAULT_FORMULAS: tuple[FormulaDef, ...] = (
    FormulaDef(
        key="achievement_pct",
        label="Achievement %",
        expression="Actual / Target * 100",
        unit="%",
        is_default=True,
        enabled=True,
    ),
    FormulaDef(
        key="variance",
        label="Variance",
        expression="Actual - Target",
        unit=None,
        is_default=True,
        enabled=True,
    ),
    FormulaDef(
        key="variance_pct",
        label="Variance %",
        expression="(Actual - Target) / Target * 100",
        unit="%",
        is_default=True,
        enabled=True,
    ),
)

FormulaStatus = Literal["ok", "div_by_zero", "missing_input", "error"]


@dataclass(frozen=True)
class FormulaResult:
    value: float | None
    status: FormulaStatus
    note: str | None = None

    def to_dict(self) -> dict[str, float | str | None]:
        return {"value": self.value, "status": self.status, "note": self.note}


class _MissingInput(Exception):
    pass


class _DivByZero(Exception):
    pass


def parse_and_validate(expression: str) -> ast.Expression:
    """Parse an expression into an AST and verify every node is on the safe whitelist."""
    expr = expression.strip()
    if not expr:
        raise UnsafeFormulaError("Formula expression cannot be empty.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise UnsafeFormulaError(f"Invalid formula syntax: {exc.msg}") from exc

    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_AST_NODES:
        raise UnsafeFormulaError(f"Formula is too complex (max {MAX_AST_NODES} AST nodes).")

    for node in nodes:
        if isinstance(node, ast.Expression):
            continue
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise UnsafeFormulaError("Only numeric constants are allowed in formulas.")
            continue
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) and node.id.lower() in ALLOWED_VARS:
                continue
            if isinstance(node.ctx, ast.Load) and node.id in ALLOWED_FUNCS:
                continue
            raise UnsafeFormulaError(f"Disallowed variable or identifier: '{node.id}'. Allowed: Actual, Target.")
        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)):
                raise UnsafeFormulaError(f"Disallowed operator: {type(node.op).__name__}.")
            continue
        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.UAdd, ast.USub)):
                raise UnsafeFormulaError(f"Disallowed unary operator: {type(node.op).__name__}.")
            continue
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCS:
                raise UnsafeFormulaError("Only abs, min, max, and round functions are allowed.")
            if node.keywords:
                raise UnsafeFormulaError("Keyword arguments are not allowed in formula function calls.")
            continue
        if isinstance(node, (ast.Load, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.UAdd, ast.USub)):
            continue
        raise UnsafeFormulaError(f"Disallowed syntax element: {type(node).__name__}.")

    return tree


def _eval_node(node: ast.AST, env: dict[str, float | None]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return float(node.value)  # type: ignore[arg-type]
    if isinstance(node, ast.Name):
        val = env.get(node.id.lower())
        if val is None:
            raise _MissingInput(node.id)
        return float(val)
    if isinstance(node, ast.UnaryOp):
        v = _eval_node(node.operand, env)
        return +v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if right == 0.0:
                raise _DivByZero()
            return left / right
        if isinstance(node.op, ast.Mod):
            if right == 0.0:
                raise _DivByZero()
            return left % right
    if isinstance(node, ast.Call):
        fn_name = node.func.id  # type: ignore[attr-defined]
        args = [_eval_node(a, env) for a in node.args]
        if fn_name == "round" and len(args) == 2:
            return float(round(args[0], int(args[1])))
        return float(ALLOWED_FUNCS[fn_name](*args))  # type: ignore[operator]
    raise UnsafeFormulaError(f"Unexpected AST node: {type(node).__name__}.")


def evaluate_formula(expression: str, *, actual: float | None, target: float | None) -> FormulaResult:
    """Safely evaluate a KPI formula, returning explicit status on division by zero or missing data."""
    try:
        tree = parse_and_validate(expression)
    except UnsafeFormulaError as exc:
        return FormulaResult(None, "error", str(exc))

    env = {"actual": actual, "target": target}
    try:
        val = _eval_node(tree, env)
    except _MissingInput as exc:
        return FormulaResult(None, "missing_input", f"Missing required input: {exc}")
    except _DivByZero:
        return FormulaResult(None, "div_by_zero", "Division by zero (target is 0)")
    except (TypeError, ValueError, OverflowError) as exc:
        return FormulaResult(None, "error", str(exc))

    if not math.isfinite(val):
        return FormulaResult(None, "error", "Result is not a finite number")
    return FormulaResult(round(val, 4), "ok", None)
