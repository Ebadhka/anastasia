"""Тесты верификатора обязательств (axiomc/verifier.py, B13.2).

Проверяем связку: requires — гипотезы, ensures — цели, подстановка
result/old(), инварианты циклов (инициализация + сохранность) и
честный `unknown` вне разрешимого фрагмента.
"""
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from axiomc.lexer import tokenize
from axiomc.parser import parse
from axiomc.loader import load
from axiomc.verifier import verify_function, verify_module
from axiomc.ast import Function

ROOT = Path(__file__).resolve().parent.parent


def _module(src: str):
    lex = tokenize(src)
    assert not lex.errors, [e.message for e in lex.errors]
    return parse(lex.tokens, src)


def _fn(src: str, name: str):
    mod = _module(src)
    for d in mod.decls:
        if isinstance(d, Function) and d.name == name:
            return mod, d
    raise AssertionError(f"функция {name!r} не найдена")


NONNEG = """
module t_nonneg

func nonneg(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    return n
}
"""

STRICT = """
module t_strict

func strict(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result > 0
{
    return n
}
"""

BUMP = """
module t_bump

func bump(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: x == old(x) + 1 and result == x
{
    x = x + 1
    return x
}
"""

RESTORE = """
module t_restore

func restore(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == old(x)
{
    x = x + 1
    return x
}
"""

SUM_UP = """
module t_sum_up

func sum_up(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    var acc: Int = 0
    while i < n invariant acc >= 0 and i >= 0 {
        acc = acc + i
        i = i + 1
    }
    return acc
}
"""

BAD_INIT = """
module t_bad_init

func bad_init(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: true
{
    var i: Int = 0
    while i < n invariant i >= 1 {
        i = i + 1
    }
    return i
}
"""

BAD_PRES = """
module t_bad_pres

func bad_pres(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: true
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        i = i - 1
    }
    return i
}
"""

CALL = """
module t_call

func use(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return n / 2
}
"""

TWO_LOOPS = """
module t_two_loops

func two_loops(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    var acc: Int = 0
    while i < n invariant i >= 0 and acc >= 0 {
        acc = acc + 0
        i = i + 1
    }
    var j: Int = 0
    while j < n invariant j >= 0 and i >= 0 {
        j = j + 1
    }
    return i
}
"""

STALE = """
module t_stale

func stale(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        i = i + 1
    }
    i = -5
    return i
}
"""


def test_simple_proven():
    mod, fn = _fn(NONNEG, "nonneg")
    r = verify_function(mod, fn)
    assert r.proven, r
    assert r.fn_name == "nonneg"
    print("verifier: simple proven ok")


def test_simple_unknown():
    mod, fn = _fn(STRICT, "strict")
    r = verify_function(mod, fn)
    assert not r.proven, r
    assert "ensures" in r.obligation, r.obligation
    print("verifier: simple unknown ok")


def test_old_subst():
    mod, fn = _fn(BUMP, "bump")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: old() subst ok")


def test_old_negative():
    mod, fn = _fn(RESTORE, "restore")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: old() negative ok")


def test_loop_proven():
    mod, fn = _fn(SUM_UP, "sum_up")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: loop invariant proven ok")


def test_loop_bad_init():
    mod, fn = _fn(BAD_INIT, "bad_init")
    r = verify_function(mod, fn)
    assert not r.proven and "инициализация" in r.obligation, r
    print("verifier: bad init unknown ok")


def test_loop_bad_preservation():
    mod, fn = _fn(BAD_PRES, "bad_pres")
    r = verify_function(mod, fn)
    assert not r.proven and "сохранность" in r.obligation, r
    print("verifier: bad preservation unknown ok")


def test_unsupported():
    mod, fn = _fn(CALL, "use")
    r = verify_function(mod, fn)
    assert not r.proven and "вне разрешимого фрагмента" in r.obligation, r
    print("verifier: unsupported unknown ok")


def test_two_loops():
    # Инвариант второго цикла опирается на факт выхода первого;
    # opaque-имена циклов не склеиваются.
    mod, fn = _fn(TWO_LOOPS, "two_loops")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: two loops ok")


def test_stale_exit_fact():
    # Факт инварианта относится к выходу из цикла, а не к финальному
    # состоянию: i = -5 после цикла не должен «доказывать» result >= 0.
    mod, fn = _fn(STALE, "stale")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: stale exit fact unknown ok")


def test_demo_module():
    # demo.axiom: add доказуем (result == a + b), fact — нелинейное
    # умножение в теле (unknown), main — вызовы (unknown).
    mod = load(ROOT / "examples" / "demo.axiom")
    results = {r.fn_name: r for r in verify_module(mod)}
    assert results["add"].proven, results["add"]
    assert not results["fact"].proven, results["fact"]
    assert not results["main"].proven, results["main"]
    print("verifier: demo module ok")


def main():
    test_simple_proven()
    test_simple_unknown()
    test_old_subst()
    test_old_negative()
    test_loop_proven()
    test_loop_bad_init()
    test_loop_bad_preservation()
    test_two_loops()
    test_stale_exit_fact()
    test_unsupported()
    test_demo_module()
    print("ALL OK")


if __name__ == "__main__":
    main()
