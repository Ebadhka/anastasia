"""Тест контрактов VM: инварианты циклов + requires/ensures ( smoke ).

Прогоняет интерпретатор на модулях с корректными и нарушенными
контрактами; ожидает конкретный результат или AnastasiaError.
"""
import sys
sys.path.insert(0, r"C:\Users\user\Desktop\OP")

from anastasia.lexer import tokenize
from anastasia.parser import parse, ParseError
from anastasia.vm import AnastasiaError, interpret

GOOD_INVARIANT = """
module good_inv

func count_up(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result == n
{
    var i: Int = 0
    var acc: Int = 0
    while i < n invariant i >= 0 and acc >= 0 {
        acc = acc + 1
        i = i + 1
    }
    return acc
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return count_up(5)
}
"""

BAD_INVARIANT = """
module bad_inv

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    var i: Int = 0
    var acc: Int = 0
    while i < 3 invariant acc >= 1 {
        acc = acc + i
        i = i + 1
    }
    return acc
}
"""

BAD_REQUIRES = """
module bad_req

func half(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: true
{
    return n / 2
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return half(-4)
}
"""

GOOD_REQUIRES = """
module good_req

func half(n: Int) -> Int
  effects: Pure
  requires: n > 0
  ensures: result * 2 <= n
{
    return n / 2
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return half(10)
}
"""

GOOD_OLD = """
module good_old

func bump(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: x == old(x) + 1 and result == x
{
    x = x + 1
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return bump(4)
}
"""

BAD_OLD = """
module bad_old

func bump(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == old(x)
{
    x = x + 1
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return bump(4)
}
"""

BAD_LET_ASSIGN = """
module bad_let

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x: Int = 0
    x = 1
    return x
}
"""


def run(label: str, src: str, expect: object) -> int:
    print(f"=== {label} ===")
    res = tokenize(src)
    if res.errors:
        print("LEX ERRORS:")
        for e in res.errors:
            print(f"  {e.line}:{e.col}: {e.message}")
        return 1
    try:
        module = parse(res.tokens, src)
    except ParseError as e:
        print(f"PARSE {e.line}:{e.col}: {e}")
        return 1
    try:
        value = interpret(module)
    except AnastasiaError as e:
        if expect == "error":
            print(f"ожидалась ошибка, получена: {e}")
            return 0
        print(f"НЕ ОЖИДАЛИ ОШИБКУ, но она есть: {e}")
        return 1
    if expect == "error":
        print(f"ОЖИДАЛИ ОШИБКУ, но значение: {value!r}")
        return 1
    if value != expect:
        print(f"НЕ СОВПАЛО: ожидали {expect!r}, получили {value!r}")
        return 1
    print(f"значение: {value!r}")
    return 0


def main() -> int:
    rc = 0
    rc |= run("корректный инвариант", GOOD_INVARIANT, expect=5)
    rc |= run("нарушенный инвариант", BAD_INVARIANT, expect="error")
    rc |= run("нарушенное requires", BAD_REQUIRES, expect="error")
    rc |= run("корректное requires", GOOD_REQUIRES, expect=5)
    rc |= run("old видит вход, ensures — текущее значение", GOOD_OLD, expect=5)
    rc |= run("нарушенное old-постусловие", BAD_OLD, expect="error")
    rc |= run("присваивание let-привязке", BAD_LET_ASSIGN, expect="error")
    print("ИТОГ:", "OK" if rc == 0 else "FAIL")
    return rc


if __name__ == "__main__":
    sys.exit(main())