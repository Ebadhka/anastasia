# -*- coding: utf-8 -*-
"""Тест B57: DCE — неиспользуемые функции не эмитятся в Rust-код."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anastasia.lexer import tokenize
from anastasia.parser import parse
from anastasia.rust import transpile


def test_dce_removes_unused():
    """Неиспользуемая функция не попадает в Rust-вывод."""
    src = """
module test

func used(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x + 1
}

func unused(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return used(1)
}
"""
    tokens = tokenize(src)
    if tokens.errors:
        raise SystemExit(f"lex errors: {tokens.errors}")
    module = parse(tokens.tokens, src)
    rust = transpile(module)
    
    assert "fn used" in rust, "используемая функция должна быть в выводе"
    assert "fn unused" not in rust, "неиспользуемая функция должна быть удалена"
    assert "fn main" in rust, "main должен быть в выводе"
    print("PASS: test_dce_removes_unused")


def test_dce_keeps_transitive():
    """Транзитивно используемые функции сохраняются."""
    src = """
module test

func a(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x + 1
}

func b(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return a(x) + 1
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return b(1)
}
"""
    tokens = tokenize(src)
    module = parse(tokens.tokens, src)
    rust = transpile(module)
    
    assert "fn a" in rust, "транзитивно используемая функция a должна быть"
    assert "fn b" in rust, "транзитивно используемая функция b должна быть"
    assert "fn main" in rust, "main должен быть в выводе"
    print("PASS: test_dce_keeps_transitive")


def test_dce_no_main():
    """Модуль без main — все функции без параметров остаются."""
    src = """
module test

func entry(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func helper(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x + 1
}
"""
    tokens = tokenize(src)
    module = parse(tokens.tokens, src)
    # Без main должна быть ошибка или fallback
    try:
        rust = transpile(module)
        # Если transpile succeeded, значит fallback сработал
        assert "fn entry" in rust or "fn helper" in rust
    except ValueError:
        pass  # Ожидаемая ошибка — нет точки входа
    print("PASS: test_dce_keeps_entry_candidates")


if __name__ == "__main__":
    test_dce_removes_unused()
    test_dce_keeps_transitive()
    test_dce_no_main()
    print("\n=== Все DCE-тесты прошли! ===")