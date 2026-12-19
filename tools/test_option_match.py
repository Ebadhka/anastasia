# -*- coding: utf-8 -*-
"""Регрессия: сопоставление с образцом для Option в VM.

Проверяет, что ветвь `Some(x)` НЕ срабатывает для значения None и наоборот:
ранее match_pattern считал любой Opt значением-Some, из-за чего
`Some(x) => x` ошибочно ловил None (значение возвращалось вместо ветви
по умолчанию).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anastasia.lexer import tokenize
from anastasia.parser import parse
from anastasia.vm import AnastasiaError, interpret

NONE_BRANCH = """
module opt_none

func pick() -> Int
{
    let found: Option<Int> = None
    return match found {
        Some(x) => x
        None => -1
    }
}

func main() -> Int { return pick() }
"""

SOME_BRANCH = """
module opt_some

func pick() -> Int
{
    let found: Option<Int> = Some(42)
    return match found {
        Some(x) => x
        None => -1
    }
}

func main() -> Int { return pick() }
"""


def run(label: str, src: str, expect: int) -> int:
    res = tokenize(src)
    if res.errors:
        print(f"[ FAIL ] {label}: lex errors: {res.errors}")
        return 1
    module = parse(res.tokens, src)
    try:
        value = interpret(module)
    except AnastasiaError as e:
        print(f"[ FAIL ] {label}: AnastasiaError: {e}")
        return 1
    if value != expect:
        print(f"[ FAIL ] {label}: ожидали {expect!r}, получили {value!r}")
        return 1
    print(f"[ PASS ] {label}: {value!r}")
    return 0


def main() -> int:
    rc = 0
    rc |= run("None -> ветвь None", NONE_BRANCH, -1)
    rc |= run("Some(42) -> ветвь Some", SOME_BRANCH, 42)
    return rc


if __name__ == "__main__":
    sys.exit(main())
