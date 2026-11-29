from __future__ import annotations

import pytest

from app.analytics.formulas import (
    DEFAULT_FORMULAS,
    UnsafeFormulaError,
    evaluate_formula,
    parse_and_validate,
)


def test_default_formulas_normal_values() -> None:
    by_key = {f.key: f.expression for f in DEFAULT_FORMULAS}
    ach = evaluate_formula(by_key["achievement_pct"], actual=95.0, target=100.0)
    var = evaluate_formula(by_key["variance"], actual=95.0, target=100.0)
    vpct = evaluate_formula(by_key["variance_pct"], actual=95.0, target=100.0)

    assert ach.status == "ok" and ach.value == 95.0
    assert var.status == "ok" and var.value == -5.0
    assert vpct.status == "ok" and vpct.value == -5.0


def test_division_by_zero_is_explicitly_flagged() -> None:
    res = evaluate_formula("Actual / Target * 100", actual=50.0, target=0.0)
    assert res.status == "div_by_zero"
    assert res.value is None
    assert res.note and "zero" in res.note.lower()

    # Variance does not divide by zero, so it still succeeds when target == 0.
    var = evaluate_formula("Actual - Target", actual=50.0, target=0.0)
    assert var.status == "ok" and var.value == 50.0


def test_missing_inputs_are_explicitly_flagged() -> None:
    res = evaluate_formula("Actual / Target * 100", actual=None, target=100.0)
    assert res.status == "missing_input" and res.value is None
    res2 = evaluate_formula("Actual - Target", actual=80.0, target=None)
    assert res2.status == "missing_input" and res2.value is None


def test_safe_whitelisted_functions_work() -> None:
    assert evaluate_formula("round(Actual / Target * 100, 1)", actual=85.0, target=90.0).value == 94.4
    assert evaluate_formula("min(Actual, Target)", actual=120.0, target=100.0).value == 100.0
    assert evaluate_formula("abs(Actual - Target)", actual=80.0, target=100.0).value == 20.0


@pytest.mark.parametrize(
    "bad_expr",
    [
        "",
        "__import__('os').system('echo pwn')",
        "open('secret.txt').read()",
        "().__class__.__bases__[0]",
        "(lambda x: x)(Actual)",
        "[x for x in [1, 2]]",
        "Actual ** 999999",
        "unknown_var + 1",
        "round(Actual, ndigits=2)",
        "'hello'",
        "True + 1",
        " + ".join(["Actual"] * 40),  # exceeds MAX_AST_NODES
    ],
)
def test_unsafe_formulas_are_rejected(bad_expr: str) -> None:
    with pytest.raises(UnsafeFormulaError):
        parse_and_validate(bad_expr)
    res = evaluate_formula(bad_expr, actual=10.0, target=10.0)
    assert res.status == "error" and res.value is None
