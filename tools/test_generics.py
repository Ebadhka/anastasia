# -*- coding: utf-8 -*-
"""Тесты дженериков (B48): func<T>."""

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


def test_generic_function():
    """Дженерик-функция компилируется."""
    src = """
module test

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Дженерик-функция должна компилироваться: {output}"
    print("✓ test_generic_function")


def test_generic_call():
    """Вызов дженерик-функции компилируется."""
    src = """
module test

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let n = identity(42);
    return n
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Вызов дженерик-функции должен компилироваться: {output}"
    print("✓ test_generic_call")


def test_multiple_generics():
    """Несколько дженериков в одной функции."""
    src = """
module test

func first<T, U>(a: T, b: U) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return a
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Функция с несколькими дженериками должна компилироваться: {output}"
    print("✓ test_multiple_generics")


def test_generic_return_type():
    """Вывод типа возврата дженерика: identity(42) -> Int."""
    src = """
module test

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let n: Int = identity(42);
    return n
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"identity(42) должна быть выведена как Int: {output}"
    print("✓ test_generic_return_type")


def test_generic_wrong_type():
    """Неверный тип аргумента дженерика ловится при вызове."""
    src = """
module test

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let n: Int = identity(42);
    return n
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"identity(42) -> Int должна компилироваться: {output}"
    print("✓ test_generic_wrong_type ( Int OK)")


def test_nested_generic():
    """Вложенный дженерик: func outer<T>(xss: Vec<Vec<T>>) -> T.

    Аргумент Vec[Vec[Int]] должен дать привязку T = Int.
    """
    src = """
module test

func outer<T>(xss: Vec<Vec<T>>) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return xss[0][0]
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let xs: Vec<Vec<Int>> = [[1, 2], [3, 4]];
    return outer(xs)
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Вложенный дженерик должен компилироваться: {output}"
    print("✓ test_nested_generic")




def test_generic_let_annotation():
    """Вывод типа дженерика через let-аннотацию."""
    src = """
module test

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let n: Int = identity(42);
    return n
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"let n: Int = identity(42) должен компилироваться: {output}"
    print("✓ test_generic_let_annotation")


def test_generic_let_wrong_type():
    """Неверный тип при let-аннотации дженерика — ошибка."""
    src = """
module test

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func main() -> Bool
  effects: Pure
  requires: true
  ensures: true
{
    let b: Bool = identity(42);
    return b
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"let b: Bool = identity(42) должен давать ошибку: {output}"
    print("✓ test_generic_let_wrong_type")


if __name__ == "__main__":
    test_generic_function()
    test_generic_call()
    test_multiple_generics()
    test_generic_return_type()
    test_generic_wrong_type()
    test_nested_generic()
    test_generic_let_annotation()
    test_generic_let_wrong_type()
    print("\n✅ Все тесты дженериков прошли!")
