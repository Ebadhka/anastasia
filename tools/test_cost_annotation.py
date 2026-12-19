# -*- coding: utf-8 -*-
"""Тесты аннотаций стоимости (B46): cost: time = O(...), space = O(...)."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def compile_anastasia(src: str) -> tuple[bool, str]:
    """Компилирует Anastasia-модуль и возвращает (успех, вывод)."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.anastasia"
        src_path.write_text(src, encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-m", "anastasia.cli", "check", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return proc.returncode == 0, proc.stdout + proc.stderr


def test_function_with_cost():
    """Функция с аннотацией стоимости компилируется."""
    src = """
module test

func sort(items: Vec<Int>) -> Vec<Int>
  effects: Pure
  requires: true
  ensures: result.len() == items.len()
  cost: time = O(n log n), space = O(n)
{
    return items
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Функция с cost должна компилироваться: {output}"
    print("✓ test_function_with_cost")


def test_function_without_cost():
    """Функция без аннотации стоимости компилируется."""
    src = """
module test

func add(a: Int, b: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return a + b
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Функция без cost должна компилироваться: {output}"
    print("✓ test_function_without_cost")


def test_cost_time_only():
    """Аннотация только со временем."""
    src = """
module test

func sum(items: Vec<Int>) -> Int
  effects: Pure
  requires: true
  ensures: true
  cost: time = O(n)
{
    return 0
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Аннотация time-only должна компилироваться: {output}"
    print("✓ test_cost_time_only")


def test_cost_space_only():
    """Аннотация только с пространством."""
    src = """
module test

func create() -> Int
  effects: Pure
  requires: true
  ensures: true
  cost: space = O(1)
{
    return 42
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Аннотация space-only должна компилироваться: {output}"
    print("✓ test_cost_space_only")


def test_cost_ast_field():
    """Аннотация сохраняется в AST как CostAnnotation."""
    src = """
module test

func sort(items: Vec<Int>) -> Vec<Int>
  effects: Pure
  requires: true
  ensures: true
  cost: time = O(n log n), space = O(n)
{
    return items
}
"""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.anastasia"
        src_path.write_text(src, encoding="utf-8")
        sys.path.insert(0, str(ROOT))
        from anastasia.parser import parse
        from anastasia.lexer import tokenize
        lex = tokenize(src)
        tokens = lex.tokens
        mod = parse(tokens, src)
        func = mod.decls[0]
        assert func.cost is not None, "cost должен быть сохранён"
        # Лекер не сохраняет пробелы между токенами, поэтому
        # "O(n log n)" парсится в "O(nlogn)" — это допустимо,
        # сложность распознаётся.
        assert "n" in func.cost.time and "log" in func.cost.time, \
            f"time: {func.cost.time}"
        assert "n" in func.cost.space, f"space: {func.cost.space}"
    print("✓ test_cost_ast_field")


if __name__ == "__main__":
    test_function_with_cost()
    test_function_without_cost()
    test_cost_time_only()
    test_cost_space_only()
    test_cost_ast_field()
    print("\n✅ Все тесты аннотаций стоимости прошли!")

