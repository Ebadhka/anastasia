"""Тесты доказательственного верификатора (anastasia/prover.py).

Фрагмент: линейная арифметика целых + булевы связки; метод — КНФ + Фурье.
Проверяем линейные формы, парсинг формул и доказательство obligations.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from anastasia.prover import prove, parse_formula, parse_lin, UnsupportedError
from anastasia.ast import BinOp, Name, Literal, UnaryOp


def test_parse_lin():
    # x + 1
    e = BinOp("+", Name("x"), Literal(1))
    l = parse_lin(e)
    assert dict(l.coeffs) == {"x": 1} and l.const == 1, l

    # 2 * x  (константа * переменная)
    e = BinOp("*", Literal(2), Name("x"))
    l = parse_lin(e)
    assert dict(l.coeffs) == {"x": 2} and l.const == 0, l

    # x - y  =>  x + (-1)*y
    e = BinOp("-", Name("x"), Name("y"))
    l = parse_lin(e)
    assert dict(l.coeffs) == {"x": 1, "y": -1} and l.const == 0, l

    # нелинейное умножение — ошибка
    try:
        parse_lin(BinOp("*", Name("x"), Name("y")))
        raise AssertionError("ожидали UnsupportedError")
    except UnsupportedError:
        pass

    print("parse_lin ok")


def _f(e):
    return parse_formula(e)


def test_prove_simple():
    # x > 0 |- x + 1 > 0
    x = Name("x")
    hyp = _f(BinOp(">", x, Literal(0)))
    goal = _f(BinOp(">", BinOp("+", x, Literal(1)), Literal(0)))
    assert prove([hyp], goal) is True
    print("prove x>0 |- x+1>0 ok")


def test_prove_unsat_hyp():
    # x > 5, x < 3 |- x > 0  (пустые посылки => тривиально)
    x = Name("x")
    h1 = _f(BinOp(">", x, Literal(5)))
    h2 = _f(BinOp("<", x, Literal(3)))
    goal = _f(BinOp(">", x, Literal(0)))
    assert prove([h1, h2], goal) is True
    print("prove unsat-hyp ok")


def test_prove_unknown():
    # |- x > 0  => unknown
    x = Name("x")
    goal = _f(BinOp(">", x, Literal(0)))
    assert prove([], goal) is False
    print("prove unknown ok")


def test_prove_conjunction():
    # x > 0 and y > 0 |- x + y > 0
    x, y = Name("x"), Name("y")
    hyp = _f(BinOp("and", BinOp(">", x, Literal(0)), BinOp(">", y, Literal(0))))
    goal = _f(BinOp(">", BinOp("+", x, y), Literal(0)))
    assert prove([hyp], goal) is True
    print("prove conjunction ok")


def test_prove_or_not():
    # (x < 0) or (x > 5) |- (x < 0) or (x > 5)  — тривиально
    x = Name("x")
    h = _f(BinOp("or", BinOp("<", x, Literal(0)), BinOp(">", x, Literal(5))))
    g = _f(BinOp("or", BinOp("<", x, Literal(0)), BinOp(">", x, Literal(5))))
    assert prove([h], g) is True
    # not (x < 0) |- x > 0  — не доказуемо (x может быть равен 0)
    h2 = _f(UnaryOp("!", BinOp("<", x, Literal(0))))
    g2 = _f(BinOp(">", x, Literal(0)))
    assert prove([h2], g2) is False
    print("prove or/not ok")


def test_prove_unsupported():
    # вызов функции — вне фрагмента, UnsupportedError
    from anastasia.ast import Call
    call = Call("f", [Literal(1)])
    try:
        parse_formula(call)
        raise AssertionError("ожидали UnsupportedError")
    except UnsupportedError:
        pass
    print("prove unsupported ok")


def test_unproven_obligation():
    """VerificationError.unproven_obligation — структурированная ошибка."""
    from anastasia.verifier import VerificationError
    err = VerificationError.unproven_obligation(
        "fact", "result == a * b", attempted_proof="linear arithmetic failed")
    assert err.error_type == "unproven"
    assert err.fn_name == "fact"
    assert "цель" in err.context
    assert err.context["цель"] == "result == a * b"
    assert err.suggestion is not None
    formatted = err.format()
    assert "fact" in formatted
    assert "не доказано" in formatted
    print("✓ test_unproven_obligation")


def main():
    test_parse_lin()
    test_prove_simple()
    test_prove_unsat_hyp()
    test_prove_unknown()
    test_prove_conjunction()
    test_prove_or_not()
    test_prove_unsupported()
    test_unproven_obligation()
    print("ALL OK")


if __name__ == "__main__":
    main()
