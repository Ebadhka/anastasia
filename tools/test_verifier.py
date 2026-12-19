"""Тесты верификатора обязательств (anastasia/verifier.py, B13.2).

Проверяем связку: requires — гипотезы, ensures — цели, подстановка
result/old(), инварианты циклов (инициализация + сохранность) и
честный `unknown` вне разрешимого фрагмента.
"""
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from anastasia.lexer import tokenize
from anastasia.parser import parse
from anastasia.loader import load
from anastasia.verifier import verify_function, verify_module
from anastasia.ast import Function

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
    return n * n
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

CALL_OK = """
module t_call_ok

func pos(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: result > 0
{
    return n
}

func caller_ok(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: result > 0
{
    return pos(n)
}
"""

CALL_FAIL = """
module t_call_fail

func pos2(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: result > 0
{
    return n
}

func caller_bad(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return pos2(n)
}
"""

CALL_FACT = """
module t_call_fact

func ident(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == n
{
    return n
}

func use(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == n
{
    return ident(n)
}
"""

CALL_BUMP = """
module t_call_bump

func bump(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: x == old(x) + 1 and result == x
{
    x = x + 1
    return x
}

func caller(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == x + 1
{
    return bump(x)
}
"""

STMT_CALL = """
module t_stmt_call

func pos3(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: true
{
    return n
}

func stmt_ok(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: true
{
    pos3(n)
    return 0
}

func stmt_bad(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    pos3(n)
    return 0
}
"""


STRUCT_OK = """
module t_struct_ok

type Box invariant v >= 0 {
  v: Int
}

func mk(n: Int) -> Box
  effects: Pure
  requires: n >= 0
  ensures: result.v == n
{
    return Box { v: n }
}

func get(b: Box) -> Int
  effects: Pure
  requires: true
  ensures: result == b.v
{
    return b.v
}

func nonneg_box(b: Box) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return b.v
}
"""

STRUCT_FAIL = """
module t_struct_fail

type Box invariant v >= 0 {
  v: Int
}

func mk_bad(n: Int) -> Box
  effects: Pure
  requires: true
  ensures: true
{
    return Box { v: n }
}
"""

SET_PARAM = """
module t_set_param

type Box invariant v >= 0 {
  v: Int
}

func set(b: Box) -> Int
  effects: Pure
  requires: true
  ensures: result == 5
{
    b.v = 5
    return b.v
}
"""

SET_LOCAL = """
module t_set_local

type Box invariant v >= 0 {
  v: Int
}

func local() -> Int
  effects: Pure
  requires: true
  ensures: result == 7
{
    var b: Box = Box { v: 3 }
    b.v = 7
    return b.v
}
"""

SET_BAD = """
module t_set_bad

type Box invariant v >= 0 {
  v: Int
}

func set_bad(b: Box) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    b.v = 0 - 1
    return b.v
}
"""

SET_ALIAS = """
module t_set_alias

type Box invariant v >= 0 {
  v: Int
}

func alias(b: Box) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let a: Box = b
    b.v = 5
    return a.v
}
"""

SET_CALL_MUT = """
module t_set_call_mut

type Box invariant v >= 0 {
  v: Int
}

func touch(b: Box) -> Int
  effects: Pure
  requires: true
  ensures: result == 1
{
    b.v = 1
    return b.v
}

func caller(m: Box) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let r: Int = touch(m)
    return m.v
}
"""

DIV_OK = """
module t_div_ok

func half(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    return n / 2
}

func parity(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result == 0 or result == 1
{
    return n % 2
}

func neg_div(n: Int) -> Int
  effects: Pure
  requires: n < 0
  ensures: result <= 0
{
    return n / 2
}
"""

DIV_REQUIRES = """
module t_div_requires

func req_ok(n: Int) -> Int
  effects: Pure
  requires: n / 2 >= 0
  ensures: result >= 0
{
    return n / 2
}
"""

DIV_BAD = """
module t_div_bad

func bad_half(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return n / 2
}
"""

DIV_LOOP = """
module t_div_loop

func loop_div(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: true
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        i = i / 2 + 1
    }
    return i
}
"""

LOOP_CALL = """
module t_loop_call

func pos4(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: true
{
    return n
}

func loop_call(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: true
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        i = i + 1
        pos4(i)
    }
    return i
}
"""

IF_OK = """
module t_if_ok

func abs(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0 and (result == n or result == -n)
{
    if n >= 0 {
        return n
    } else {
        return -n
    }
}

func max(a: Int, b: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= a and result >= b and (result == a or result == b)
{
    if a >= b {
        return a
    } else {
        return b
    }
}

func early(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: n < 0 or result == n
{
    if n < 0 {
        return 0 - n
    }
    return n
}

func nested(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    if n >= 0 {
        if n > 10 {
            return n
        } else {
            return 10
        }
    } else {
        return 0 - n
    }
}

func clamp(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    var r: Int = 0
    if n > 0 {
        r = n
    }
    return r
}
"""

IF_BAD = """
module t_if_bad

func bad(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    if n >= 0 {
        return n
    } else {
        return n
    }
}
"""

RECURSIVE_SELF = """
module t_recursive_self

func fact(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    if n == 0 {
        return 1
    }
    return n + fact(n - 1)
}
"""

RECURSIVE_MEASURED = """
module t_recursive_measured

func fact(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 1
    }
    return n + fact(n - 1)
}

func sum_to(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return n + sum_to(n - 1)
}
"""

ACKERMANN = """
module t_ackermann

func ack(m: Int, n: Int) -> Int
  effects: Pure
  requires: m >= 0 and n >= 0
  ensures: result >= 0
  measure: m, n
{
    if m == 0 {
        return n + 1
    }
    if n == 0 {
        return ack(m - 1, 1)
    }
    return ack(m - 1, ack(m, n - 1))
}
"""

LEX_BAD = """
module t_lex_bad

func f(m: Int, n: Int) -> Int
  effects: Pure
  requires: m >= 0 and n >= 0
  ensures: result >= 0
  measure: m, n
{
    if m == 0 {
        return n
    }
    return f(m, n)
}
"""

RECURSIVE_NO_MEASURE = """
module t_recursive_no_measure

func fact(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    if n == 0 {
        return 1
    }
    return n + fact(n - 1)
}
"""

RECURSIVE_BAD_MEASURE = """
module t_recursive_bad_measure

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: 0
{
    return f(n + 1)
}
"""

RECURSIVE_MUTUAL = """
module t_recursive_mutual

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    if n == 0 {
        return 0
    }
    return odd(n - 1)
}

func odd(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    if n == 0 {
        return 0
    }
    return even(n - 1)
}
"""

MUTUAL_MEASURED = """
module t_mutual_measured

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return odd(n - 1)
}

func odd(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return even(n - 1)
}
"""

MUTUAL_MISMATCH = """
module t_mutual_mismatch

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return odd(n - 1)
}

func odd(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: 2 * n
{
    if n == 0 {
        return 0
    }
    return even(n - 1)
}
"""

MUTUAL_RENAMED = """
module t_mutual_renamed

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return odd(n - 1)
}

func odd(k: Int) -> Int
  effects: Pure
  requires: k >= 0
  ensures: result >= 0
  measure: k
{
    if k == 0 {
        return 0
    }
    return even(k - 1)
}
"""

MUTUAL_ARITY = """
module t_mutual_arity

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return odd(n - 1, 0)
}

func odd(n: Int, acc: Int) -> Int
  effects: Pure
  requires: n >= 0 and acc >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return acc
    }
    return even(n - 1)
}
"""

MUTUAL_ARITY_MISMATCH = """
module t_mutual_arity_mismatch

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return odd(n - 1, 0)
}

func odd(n: Int, acc: Int) -> Int
  effects: Pure
  requires: n >= 0 and acc >= 0
  ensures: result >= 0
  measure: n + acc
{
    if n == 0 {
        return acc
    }
    return even(n - 1)
}
"""

RECURSIVE_MUTUAL_GROUP = """
module t_recursive_mutual_group

func even(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
  measure: n
{
    if n == 0 {
        return 0
    }
    return odd(n - 1)
}

func odd(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    if n == 0 {
        return 0
    }
    return even(n - 1)
}
"""

IF_IN_LOOP = """
module t_if_in_loop

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: true
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        i = i + 1
        if i > 0 {
            i = i + 0
        }
    }
    return i
}
"""

LOOP_BRANCH = """
module t_loop_branch

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    var s: Int = 0
    while i < n invariant i >= 0 and s >= 0 {
        if i >= 0 {
            s = s + 2
        } else {
            s = s + 1
        }
        i = i + 1
    }
    return i
}
"""

LOOP_BRANCH_BAD = """
module t_loop_branch_bad

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    var s: Int = 0
    while i < n invariant i >= 0 and s >= 0 {
        if i >= 0 {
            s = s - 1
        } else {
            s = s + 1
        }
        i = i + 1
    }
    return i
}
"""

LOOP_BRANCH_CALL = """
module t_loop_branch_call

func dec(x: Int) -> Int
  effects: Pure
  requires: x >= 1
  ensures: result >= 0
{
    return x - 1
}

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = n
    while i > 0 invariant i >= 0 {
        if i >= 1 {
            i = dec(i)
        } else {
            i = 0
        }
    }
    return i
}
"""

MATCH_ENUM = """
module t_match_enum

enum Color { Red Green Blue }

func code(c: Color) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0 and result <= 2
{
    return match c {
        Red => 0
        Green => 1
        Blue => 2
    }
}
"""

MATCH_INT = """
module t_match_int

func keep(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == n or n == 0
{
    return match n {
        0 => 0
        _ => n
    }
}
"""

MATCH_OPTION_RESULT = """
module t_match_opt_res

func opt(o: Option<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result == 0 or result == 1
{
    return match o {
        Some(x) => 1
        None => 0
    }
}

func res(r: Result<Int, Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match r {
        Ok(v) => 1
        Err(e) => 0
    }
}
"""

MATCH_NONEXHAUSTIVE = """
module t_match_nonexhaustive

enum Color { Red Green Blue }

func bad(c: Color) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match c {
        Red => 0
        Green => 1
    }
}
"""

MATCH_NESTED = """
module t_match_nested

func nested(o: Option<Option<Int>>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match o {
        Some(Some(x)) => x
        Some(None) => 0
        None => 0
    }
}
"""

MATCH_IN_LOOP = """
module t_match_in_loop

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        match i {
            0 => i
            _ => i + 0
        }
        i = i + 1
    }
    return i
}
"""

MATCH_SUBJECT_REQUIRES = """
module t_match_subject_requires

enum Res { Ok(Int) Err(Int) }

func mk(k: Int) -> Res
  effects: Pure
  requires: k >= 0
  ensures: true
{
    return Ok(k)
}

func use_bad(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match mk(n) {
        Ok(v) => 1
        Err(e) => 0
    }
}

func use_ok(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    return match mk(n) {
        Ok(v) => 1
        Err(e) => 0
    }
}
"""

MATCH_PAYLOAD = """
module t_match_payload

type Money invariant amount >= 0 {
    amount: Int
}

type Debt {
    amount: Int
}

enum Wallet { Empty Filled(Money) }

func balance(w: Wallet) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match w {
        Empty => 0
        Filled(m) => m.amount
    }
}

func opt_balance(o: Option<Money>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match o {
        Some(m) => m.amount
        None => 0
    }
}

enum Bag { Nothing Stuff(Debt) }

func bad_balance(b: Bag) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return match b {
        Nothing => 0
        Stuff(d) => d.amount
    }
}
"""

MATCH_LOOP_STEP = """
module t_match_loop_step

enum Speed { Fast Slow }

func run(n: Int, s: Speed) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        let d: Int = match s {
            Fast => 2
            Slow => 1
        }
        i = i + d
    }
    return i
}

func bad_run(n: Int, s: Speed) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        let d: Int = match s {
            Fast => -1
            Slow => 1
        }
        i = i + d
    }
    return i
}
"""

MATCH_LOOP_CALLS = """
module t_match_loop_calls

enum Speed { Fast Slow }

func tick(x: Int) -> Int
  effects: Pure
  requires: x >= 0
  ensures: result >= 0
{
    return x
}

func loop_calls(n: Int, s: Speed) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var i: Int = 0
    while i < n invariant i >= 0 {
        match s {
            Fast => tick(i)
            Slow => tick(i + 0)
        }
        i = i + 1
    }
    return i
}
"""

MATCH_SHADOW = """
module t_match_shadow

func shadow(o: Option<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    var x: Int = 1
    match o {
        Some(x) => x
        None => 0
    }
    return x
}
"""

MATCH_CTOR = """
module t_match_ctor

enum Res { Good(Int) Bad(Int) }

func mk(k: Int) -> Res
  effects: Pure
  requires: k >= 0
  ensures: true
{
    return Good(k)
}

func mk_bad(k: Int) -> Res
  effects: Pure
  requires: true
  ensures: true
{
    return Good(k, k)
}

func need(x: Int) -> Int
  effects: Pure
  requires: x > 0
  ensures: result >= 0
{
    return x
}

func ctor_arg_bad(n: Int) -> Res
  effects: Pure
  requires: true
  ensures: true
{
    return Good(need(n))
}

func ctor_arg_ok(n: Int) -> Res
  effects: Pure
  requires: n > 0
  ensures: true
{
    return Good(need(n))
}
"""

FOR_RANGE = """
module t_for_range

func count(from: Int, to: Int) -> Int
  effects: Pure
  requires: from >= 0
  ensures: result >= 0
{
    var c: Int = 0
    for i in from..to invariant c >= 0 and i >= from {
        c = c + 1
    }
    return c
}

func tick(x: Int) -> Int
  effects: Pure
  requires: x >= 0
  ensures: result >= 0
{
    return x
}

func auto(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    for i in 0..n {
        tick(i)
    }
    return 0
}

func empty() -> Int
  effects: Pure
  requires: true
  ensures: result == 0
{
    var acc: Int = 0
    for i in 5..1 {
        acc = acc + i
    }
    return acc
}

func bad_inv(from: Int, to: Int) -> Int
  effects: Pure
  requires: from >= 0
  ensures: result >= 0
{
    var c: Int = 0
    for i in from..to invariant c > 0 {
        c = c + 1
    }
    return c
}

func vec_loop(xs: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    for x in xs {
        let y: Int = x
    }
    return 0
}
"""

ENS_CALL = """
module t_ens_call

func pos(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: result > 0
{
    return n
}

func g_bad(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: pos(n) > 0
{
    return n
}

func g_ok(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: pos(n) > 0
{
    return n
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
    # Ackermann encoding: нелинейное произведение n * n — атом,
    # обязательство ensures честно не доказано (unknown).
    mod, fn = _fn(CALL, "use")
    r = verify_function(mod, fn)
    assert not r.proven, r
    assert "не доказано" in r.obligation or "обязательство ensures" in r.obligation, r
    print("verifier: nonlinear unknown ok")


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


def test_call_requires_ok():
    mod, fn = _fn(CALL_OK, "caller_ok")
    assert verify_function(mod, fn).proven
    mod, fn = _fn(CALL_OK, "pos")
    assert verify_function(mod, fn).proven
    print("verifier: call requires proven ok")


def test_call_requires_fail():
    mod, fn = _fn(CALL_FAIL, "caller_bad")
    r = verify_function(mod, fn)
    assert not r.proven and "requires" in r.obligation, r
    assert "pos2" in r.obligation, r
    print("verifier: call requires unknown ok")


def test_call_ensures_fact():
    mod, fn = _fn(CALL_FACT, "use")
    assert verify_function(mod, fn).proven
    print("verifier: call ensures fact ok")


def test_call_reassigned_param_old():
    # bump переприсваивает x: на месте вызова result == old(x) + 1,
    # т.е. возвращаемое значение на 1 больше аргумента.
    mod = _module(CALL_BUMP)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    assert verify_function(mod, fns["bump"]).proven
    assert verify_function(mod, fns["caller"]).proven
    print("verifier: call old()/reassigned param ok")


def test_stmt_call():
    mod = _module(STMT_CALL)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    assert verify_function(mod, fns["stmt_ok"]).proven
    r = verify_function(mod, fns["stmt_bad"])
    assert not r.proven and "вызов pos3" in r.obligation, r
    print("verifier: statement call ok")


def test_struct_invariant_ok():
    mod = _module(STRUCT_OK)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    # Конструктор: n >= 0 доказывает инвариант Box; ensures result.v == n.
    assert verify_function(mod, fns["mk"]).proven
    # Поле параметра-записи: result == b.v.
    assert verify_function(mod, fns["get"]).proven
    # Инвариант типа-параметра даёт факт b.v >= 0.
    assert verify_function(mod, fns["nonneg_box"]).proven
    print("verifier: struct invariant proven ok")


def test_struct_invariant_fail():
    mod, fn = _fn(STRUCT_FAIL, "mk_bad")
    r = verify_function(mod, fn)
    assert not r.proven and "инвариант типа Box" in r.obligation, r
    print("verifier: struct invariant unknown ok")


def test_field_assign_proven():
    # Мутация параметра: b.v = 5 обновляет запись, инвариант 5 >= 0 и result == 5.
    mod, fn = _fn(SET_PARAM, "set")
    assert verify_function(mod, fn).proven
    # Мутация локальной var-записи.
    mod, fn = _fn(SET_LOCAL, "local")
    assert verify_function(mod, fn).proven
    print("verifier: field assign proven ok")


def test_field_assign_bad_invariant():
    mod, fn = _fn(SET_BAD, "set_bad")
    r = verify_function(mod, fn)
    assert not r.proven and "после присваивания" in r.obligation, r
    print("verifier: field assign bad invariant unknown ok")


def test_field_assign_alias():
    # let a = b копирует ссылку; мутация b.v задела бы a — honest unknown.
    mod, fn = _fn(SET_ALIAS, "alias")
    r = verify_function(mod, fn)
    assert not r.proven and "алиасинг" in r.obligation, r
    print("verifier: field assign alias unknown ok")


def test_field_assign_call_mutation():
    mod = _module(SET_CALL_MUT)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    assert verify_function(mod, fns["touch"]).proven
    # caller передаёт m в touch (мутирует b.v); чтение m.v после вызова — unknown.
    r = verify_function(mod, fns["caller"])
    assert not r.proven and "изменена вызовом" in r.obligation, r
    print("verifier: field assign call mutation unknown ok")


def test_struct_modules():
    # money.anastasia: инвариант Money, конструктор zero и чтение поля cents.
    money = load(ROOT / "examples" / "money.anastasia")
    results = {r.fn_name: r for r in verify_module(money)}
    assert results["zero"].proven, results["zero"]
    assert results["cents"].proven, results["cents"]
    # main.anastasia: через импорт money — все обязательства доказаны.
    main_mod = load(ROOT / "examples" / "main.anastasia")
    for r in verify_module(main_mod):
        assert r.proven, r
    print("verifier: struct modules (money/main) ok")


def test_division_proven():
    mod = _module(DIV_OK)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("half", "parity", "neg_div"):
        r = verify_function(mod, fns[name])
        assert r.proven, r
    print("verifier: division/remainder proven ok")


def test_division_in_requires():
    # Аксиома частного из requires должна попасть в гипотезы (req_ctx).
    mod, fn = _fn(DIV_REQUIRES, "req_ok")
    assert verify_function(mod, fn).proven
    print("verifier: division in requires ok")


def test_division_unknown():
    mod, fn = _fn(DIV_BAD, "bad_half")
    r = verify_function(mod, fn)
    assert not r.proven and "ensures" in r.obligation, r
    print("verifier: division unknown ok")


def test_division_in_loop_unsupported():
    mod, fn = _fn(DIV_LOOP, "loop_div")
    r = verify_function(mod, fn)
    assert not r.proven and "в цикле" in r.obligation, r
    print("verifier: division in loop unknown ok")


def test_call_in_loop_sees_updated_state():
    # Вызов в теле цикла видит step_env (i = i + 1), а не состояние до цикла:
    # requires pos4(i > 0) следует из инварианта i >= 0.
    mod = _module(LOOP_CALL)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    assert verify_function(mod, fns["loop_call"]).proven
    print("verifier: call in loop uses step state ok")


def test_if_paths_proven():
    # Ветвление и ранний возврат: каждая ветвь — отдельный путь со своими
    # фактами (abs, max, ранний return, вложенный if, if без else).
    mod = _module(IF_OK)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("abs", "max", "early", "nested", "clamp"):
        r = verify_function(mod, fns[name])
        assert r.proven, (name, r)
    print("verifier: if/else paths proven ok")


def test_if_paths_unknown():
    # В обеих ветвях result := n, предусловия нет — ensures result >= 0
    # не доказать (пути не дают факта о знаке n).
    mod, fn = _fn(IF_BAD, "bad")
    r = verify_function(mod, fn)
    assert not r.proven and "ensures" in r.obligation, r
    print("verifier: if/else unknown ok")


def test_if_in_loop_proven():
    # B26: ветвление внутри тела цикла теперь path-sensitive — сохранность
    # инварианта проверяется на каждом пути, поэтому цикл доказуем.
    mod, fn = _fn(IF_IN_LOOP, "f")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: if in loop proven ok")


def test_loop_branch_preservation_proven():
    # B26: обе ветви присваивают, инвариант сохраняется на каждом пути.
    mod, fn = _fn(LOOP_BRANCH, "f")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: loop branch proven ok")


def test_loop_branch_preservation_unknown():
    # В then-ветви s = s - 1: инвариант s >= 0 не сохраняется — честный
    # unknown именно про сохранность, а не про «ветвления».
    mod, fn = _fn(LOOP_BRANCH_BAD, "f")
    r = verify_function(mod, fn)
    assert not r.proven and "сохранность" in r.obligation, r
    print("verifier: loop branch bad unknown ok")


def test_loop_branch_call_requires_proven():
    # Вызов в ветви видит её условие: dec(i) требует i >= 1, а ветвь
    # выполняется при i >= 1 — requires доказан, цикл доказуем.
    mod = _module(LOOP_BRANCH_CALL)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["f"])
    assert r.proven, r
    print("verifier: loop branch call requires proven ok")


def test_match_enum_proven():
    # B27: match по enum — путь на вариант, ensures по каждой ветви.
    mod, fn = _fn(MATCH_ENUM, "code")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: match enum proven ok")


def test_match_int_conditional_proven():
    # Литеральный match: факты ветвей (n == 0 / n != 0) доказывают
    # условное постусловие.
    mod, fn = _fn(MATCH_INT, "keep")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: match int conditional proven ok")


def test_match_option_result_proven():
    # Option/Result: ветви Some/None и Ok/Err дают разные пути.
    mod = _module(MATCH_OPTION_RESULT)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("opt", "res"):
        r = verify_function(mod, fns[name])
        assert r.proven, (name, r)
    print("verifier: match option/result proven ok")


def test_match_nonexhaustive_unknown():
    # Верификатор не полагается на тайпер: неисчерпывающий match — unknown.
    mod, fn = _fn(MATCH_NONEXHAUSTIVE, "bad")
    r = verify_function(mod, fn)
    assert not r.proven and "исчерпыва" in r.obligation, r
    print("verifier: match non-exhaustive unknown ok")


def test_match_nested_pattern_unknown():
    # Вложенный конструкторный шаблон вне фрагмента.
    mod, fn = _fn(MATCH_NESTED, "nested")
    r = verify_function(mod, fn)
    assert not r.proven and "вложенные шаблоны" in r.obligation, r
    print("verifier: match nested pattern unknown ok")


def test_match_in_loop_proven():
    # B29: match в теле цикла разворачивается по ветвям витка —
    # сохранность инварианта проверяется на каждом пути.
    mod, fn = _fn(MATCH_IN_LOOP, "f")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: match in loop proven ok")


def test_match_subject_requires_checked():
    # Вызов в субъекте match обязан дать обязательство requires: при
    # requires use_bad: true (а mk требует n >= 0) — честный unknown;
    # при requires use_ok: n >= 0 — доказано.
    mod = _module(MATCH_SUBJECT_REQUIRES)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    bad = verify_function(mod, fns["use_bad"])
    assert not bad.proven and "requires" in bad.obligation, bad
    good = verify_function(mod, fns["use_ok"])
    assert good.proven, good
    print("verifier: match subject requires checked ok")


def test_match_struct_payload_proven():
    # B28: payload-запись связывается как _Struct, её инвариант типа —
    # гипотеза ветви: Filled(m) => m.amount доказывает result >= 0.
    mod = _module(MATCH_PAYLOAD)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("balance", "opt_balance"):
        r = verify_function(mod, fns[name])
        assert r.proven, (name, r)
    print("verifier: match struct payload proven ok")


def test_match_struct_payload_no_invariant_unknown():
    # Без инварианта типа факта о знаке payload нет — честный unknown.
    mod = _module(MATCH_PAYLOAD)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["bad_balance"])
    assert not r.proven and "ensures" in r.obligation, r
    print("verifier: match struct payload no invariant unknown ok")


def test_match_loop_step_proven():
    # B29: match-значение let в теле цикла — путь на ветвь витка.
    mod = _module(MATCH_LOOP_STEP)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["run"])
    assert r.proven, r
    bad = verify_function(mod, fns["bad_run"])
    assert not bad.proven and "сохранность" in bad.obligation, bad
    print("verifier: match loop step proven ok")


def test_match_loop_calls_proven():
    # match-statement в витке: requires вызываемого доказывается из
    # инварианта и пути ветви.
    mod = _module(MATCH_LOOP_CALLS)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["loop_calls"])
    assert r.proven, r
    print("verifier: match loop calls proven ok")


def test_match_payload_binding_scoped():
    # Payload-имя Some(x) не затеняет внешнюю x после match-statement.
    mod, fn = _fn(MATCH_SHADOW, "shadow")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: match payload binding scoped ok")


def test_ctor_value_proven():
    # B30: конструктор варианта — чистое значение, функция-конструктор
    # доказуема (раньше — «нет контракта вызываемой функции»).
    mod, fn = _fn(MATCH_CTOR, "mk")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: constructor value proven ok")


def test_ctor_arity_unknown():
    # Неверная арность конструктора — честный unknown.
    mod, fn = _fn(MATCH_CTOR, "mk_bad")
    r = verify_function(mod, fn)
    assert not r.proven and "арности" in r.obligation, r
    print("verifier: constructor arity unknown ok")


def test_ctor_argument_requires_checked():
    # Аргумент конструктора вычисляется: requires вызова внутри него
    # проверяется (bad — unknown, ok — proven).
    mod = _module(MATCH_CTOR)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    bad = verify_function(mod, fns["ctor_arg_bad"])
    assert not bad.proven and "requires" in bad.obligation, bad
    good = verify_function(mod, fns["ctor_arg_ok"])
    assert good.proven, good
    print("verifier: constructor argument requires checked ok")


def test_for_range_invariant_proven():
    # B31: for по диапазону с явным инвариантом — как while.
    mod = _module(FOR_RANGE)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["count"])
    assert r.proven, r
    print("verifier: for range invariant proven ok")


def test_for_auto_invariant_proven():
    # Авто-инвариант `i >= 0` (постоянный старт) доказывает requires вызова.
    mod = _module(FOR_RANGE)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["auto"])
    assert r.proven, r
    print("verifier: for auto invariant proven ok")


def test_for_empty_range_proven():
    # Постоянный пустой диапазон 5..1 — ноль итераций, тело недостижимо.
    mod = _module(FOR_RANGE)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["empty"])
    assert r.proven, r
    print("verifier: for empty range proven ok")


def test_for_bad_invariant_unknown():
    mod = _module(FOR_RANGE)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["bad_inv"])
    assert not r.proven and "инициализация" in r.obligation, r
    print("verifier: for bad invariant unknown ok")


def test_for_vec_unknown():
    # for по Vec — теперь реализован (B32.2), vec_loop должен быть доказуем.
    mod = _module(FOR_RANGE)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["vec_loop"])
    assert r.proven, r
    print("verifier: for vec proven ok (B32.2)")


def test_call_in_ensures_checked():
    # Вызов в ensures регистрирует обязательство requires; оно должно
    # проверяться (иначе контракт callee использован незвучно).
    mod = _module(ENS_CALL)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    assert verify_function(mod, fns["g_ok"]).proven
    r = verify_function(mod, fns["g_bad"])
    assert not r.proven and "requires" in r.obligation, r
    print("verifier: call in ensures checked ok")


def test_demo_module():
    # demo.anastasia: add и main доказуемы (main — через контракты add/fact),
    # fact — нелинейное умножение в теле (unknown).
    mod = load(ROOT / "examples" / "demo.anastasia")
    results = {r.fn_name: r for r in verify_module(mod)}
    assert results["add"].proven, results["add"]
    assert results["main"].proven, results["main"]
    assert not results["fact"].proven, results["fact"]
    print("verifier: demo module ok")


def test_recursive_unknown():
    # Рекурсивный вызов не раскрывается циклически: честный unknown.
    mod, fn = _fn(RECURSIVE_SELF, "fact")
    r = verify_function(mod, fn)
    assert not r.proven, r
    assert "рекурсивная" in r.obligation, r.obligation
    print("verifier: recursive unknown ok")


def test_mutual_recursive_unknown():
    mod = _module(RECURSIVE_MUTUAL)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("even", "odd"):
        r = verify_function(mod, fns[name])
        assert not r.proven, r
        assert "рекурсивная" in r.obligation, r.obligation
    print("verifier: mutual recursive unknown ok")


def test_recursive_measured_proven():
    # Рекурсия с measure: само-вызов законен при убывании меры,
    # неотрицательность меры — отдельная FM-цель (B21.2).
    mod, fn = _fn(RECURSIVE_MEASURED, "fact")
    r = verify_function(mod, fn)
    assert r.proven, r
    mod, fn = _fn(RECURSIVE_MEASURED, "sum_to")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: recursive measured proven ok")


def test_recursive_no_measure_unknown():
    # Рекурсия без measure — прежний честный unknown (B20).
    mod, fn = _fn(RECURSIVE_NO_MEASURE, "fact")
    r = verify_function(mod, fn)
    assert not r.proven and "measure" in r.obligation, r.obligation
    print("verifier: recursive no measure unknown ok")


def test_recursive_bad_measure_unknown():
    # Мера не убывает в точке вызова — индукционная рамка не срабатывает.
    mod, fn = _fn(RECURSIVE_BAD_MEASURE, "f")
    r = verify_function(mod, fn)
    assert not r.proven and "убывание меры" in r.obligation, r.obligation
    print("verifier: recursive bad measure unknown ok")


def test_ackermann_lexicographic_proven():
    # Лексикографическая мера (B24): ack(m, n) убывает по (m, n) — вызов
    # ack(m, n - 1) держит m равным и убывает по n, а ack(m - 1, ·) убывает
    # по старшей компоненте. Обе цели — в линейном фрагменте FM.
    mod, fn = _fn(ACKERMANN, "ack")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: ackermann lexicographic proven ok")


def test_lex_measure_nondecreasing_unknown():
    # Ни одна компонента меры не убывает в точке вызова — честный unknown.
    mod, fn = _fn(LEX_BAD, "f")
    r = verify_function(mod, fn)
    assert not r.proven and "убывание меры" in r.obligation, r.obligation
    print("verifier: lex measure nondecreasing unknown ok")


def test_mutual_measured_proven():
    # Взаимная рекурсия с общей measure по группе SCC: оба узла доказуемы
    # при убывающей мере (B22.1).
    mod = _module(MUTUAL_MEASURED)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("even", "odd"):
        r = verify_function(mod, fns[name])
        assert r.proven, (name, r)
    print("verifier: mutual measured proven ok")


def test_mutual_renamed_params_proven():
    # Мера одна и та же с точностью до имени параметра (n против k):
    # α-эквивалентность measure признаёт общую меру — оба узла доказуемы (B23).
    mod = _module(MUTUAL_RENAMED)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("even", "odd"):
        r = verify_function(mod, fns[name])
        assert r.proven, (name, r)
    print("verifier: mutual renamed params proven ok")


def test_mutual_measure_mismatch_unknown():
    # Разные measure у функций одной группы не обоснованы — честный unknown.
    mod = _module(MUTUAL_MISMATCH)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("even", "odd"):
        r = verify_function(mod, fns[name])
        assert not r.proven, (name, r)
        assert "не совпадают" in r.obligation, r.obligation
    print("verifier: mutual measure mismatch unknown ok")


def test_mutual_arity_proven():
    # B25: общая мера сравнивается по реально используемым именам, поэтому
    # разные арности не мешают: even(n) и odd(n, acc) с мерой `n` — общая
    # мера, оба узла доказуемы.
    mod = _module(MUTUAL_ARITY)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("even", "odd"):
        r = verify_function(mod, fns[name])
        assert r.proven, (name, r)
    print("verifier: mutual measure arity proven ok")


def test_mutual_arity_mismatch_unknown():
    # Разные арности не оправдывают разные меры: `n` против `n + acc` —
    # используемые имена не биективны, честный unknown.
    mod = _module(MUTUAL_ARITY_MISMATCH)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    for name in ("even", "odd"):
        r = verify_function(mod, fns[name])
        assert not r.proven, (name, r)
        assert "не совпадают" in r.obligation, r.obligation
    print("verifier: mutual measure arity mismatch unknown ok")


def test_mutual_group_missing_measure_unknown():
    # У члена группы нет measure — индукция для всей группы невозможна.
    mod = _module(RECURSIVE_MUTUAL_GROUP)
    fns = {d.name: d for d in mod.decls if isinstance(d, Function)}
    r = verify_function(mod, fns["even"])
    assert not r.proven, r
    assert "measure не задана" in r.obligation, r.obligation
    print("verifier: mutual group missing measure unknown ok")


# ---------------------------------------------------------------------------
# B32: теория Vec — длина, индексация, push
# ---------------------------------------------------------------------------

VEC_LEN_OK = """
module t_vec_len_ok

func len_of(xs: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return xs.len()
}
"""

VEC_LEN_KNOWN = """
module t_vec_len_known

func known_len(xs: Vec<Int>) -> Int
  effects: Pure
  requires: xs.len() == 5
  ensures: result == 5
{
    return xs.len()
}
"""

VEC_PUSH_LEN = """
module t_vec_push_len

func push_len(xs: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    let ys: Vec<Int> = xs.push(1)
    return ys.len()
}
"""

VEC_INDEX_BAD = """
module t_vec_index_bad

func idx(xs: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return xs[0]
}
"""


def test_vec_len_trivial():
    # B32: len без условий — ensures не доказуется (честный unknown).
    mod, fn = _fn(VEC_LEN_OK, "len_of")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: vec len trivial unknown ok")


def test_vec_len_known():
    # B32: при условии на длину ensures доказуется.
    mod, fn = _fn(VEC_LEN_KNOWN, "known_len")
    r = verify_function(mod, fn)
    assert r.proven, r
    print("verifier: vec len known proven ok")


def test_vec_push_len_trivial():
    # B32: push + len без условий — ensures не доказуется.
    mod, fn = _fn(VEC_PUSH_LEN, "push_len")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: vec push len trivial unknown ok")


def test_vec_index_bad():
    # B32: индексация без доказательства корректности индекса — unknown.
    mod, fn = _fn(VEC_INDEX_BAD, "idx")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: vec index bad unknown ok")


# ---------------------------------------------------------------------------
# B32.2: for x in xs — обход по индексам
# ---------------------------------------------------------------------------

VEC_FOR_SUM = """
module t_vec_for_sum

func sum_vec(xs: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    let total: Int = 0
    for x in xs {
        total = total + x
    }
    return total
}
"""

VEC_FOR_LEN = """
module t_vec_for_len

func count_vec(xs: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    let count: Int = 0
    for x in xs {
        count = count + 1
    }
    return count
}
"""


def test_vec_for_sum_trivial():
    # B32.2: for x in xs — ensures не доказуется (честный unknown).
    mod, fn = _fn(VEC_FOR_SUM, "sum_vec")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: vec for sum trivial unknown ok")


def test_vec_for_len_trivial():
    # B32.2: for x in xs с подсчётом — ensures не доказуется.
    mod, fn = _fn(VEC_FOR_LEN, "count_vec")
    r = verify_function(mod, fn)
    assert not r.proven, r
    print("verifier: vec for len trivial unknown ok")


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
    test_call_requires_ok()
    test_call_requires_fail()
    test_call_ensures_fact()
    test_call_reassigned_param_old()
    test_stmt_call()
    test_struct_invariant_ok()
    test_struct_invariant_fail()
    test_field_assign_proven()
    test_field_assign_bad_invariant()
    test_field_assign_alias()
    test_field_assign_call_mutation()
    test_struct_modules()
    test_division_proven()
    test_division_in_requires()
    test_division_unknown()
    test_division_in_loop_unsupported()
    test_call_in_loop_sees_updated_state()
    test_if_paths_proven()
    test_if_paths_unknown()
    test_if_in_loop_proven()
    test_loop_branch_preservation_proven()
    test_loop_branch_preservation_unknown()
    test_loop_branch_call_requires_proven()
    test_match_enum_proven()
    test_match_int_conditional_proven()
    test_match_option_result_proven()
    test_match_nonexhaustive_unknown()
    test_match_nested_pattern_unknown()
    test_match_in_loop_proven()
    test_match_subject_requires_checked()
    test_match_struct_payload_proven()
    test_match_struct_payload_no_invariant_unknown()
    test_match_loop_step_proven()
    test_match_loop_calls_proven()
    test_match_payload_binding_scoped()
    test_ctor_value_proven()
    test_ctor_arity_unknown()
    test_ctor_argument_requires_checked()
    test_for_range_invariant_proven()
    test_for_auto_invariant_proven()
    test_for_empty_range_proven()
    test_for_bad_invariant_unknown()
    test_for_vec_unknown()
    test_call_in_ensures_checked()
    test_demo_module()
    test_recursive_unknown()
    test_mutual_recursive_unknown()
    test_recursive_measured_proven()
    test_recursive_no_measure_unknown()
    test_recursive_bad_measure_unknown()
    test_ackermann_lexicographic_proven()
    test_lex_measure_nondecreasing_unknown()
    test_mutual_measured_proven()
    test_mutual_renamed_params_proven()
    test_mutual_measure_mismatch_unknown()
    test_mutual_arity_proven()
    test_mutual_arity_mismatch_unknown()
    test_mutual_group_missing_measure_unknown()
    test_vec_len_trivial()
    test_vec_len_known()
    test_vec_push_len_trivial()
    test_vec_index_bad()
    test_vec_for_sum_trivial()
    test_vec_for_len_trivial()
    print("ALL OK")


if __name__ == "__main__":
    main()
