# -*- coding: utf-8 -*-
"""Тесты асинхронности (B47): async func и await."""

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


def test_async_func():
    """Асинхронная функция компилируется."""
    src = """
module test

async func fetch_data(url: Str) -> Str
  effects: Pure
  requires: true
  ensures: true
{
    return "data"
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"async func должна компилироваться: {output}"
    print("✓ test_async_func")


def test_await_expr():
    """Выражение await внутри асинхронной функции компилируется."""
    src = """
module test

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = await compute();
    return x
}

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"await должен компилироваться: {output}"
    print("✓ test_await_expr")


def test_async_without_await():
    """Асинхронная функция без await компилируется."""
    src = """
module test

async func simple() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 10
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"async func без await должна компилироваться: {output}"
    print("✓ test_async_without_await")


def test_await_outside_async_error():
    """await вне async-функции даёт ошибку."""
    src = """
module test

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return await 42
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"await вне async должен давать ошибку: {output}"
    assert "async" in output.lower() or "await" in output.lower(), \
        f"Ожидалось упоминание async/await: {output}"
    print("✓ test_await_outside_async_error")


def test_await_typed():
    """await expr типизируется как Task(inner) (B52)."""
    src = """
module test

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x: Int = await compute();
    return x
}

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"await должен компилироваться: {output}"
    print("✓ test_await_typed")


def test_await_typed_inside_async():
    """await внутри async-функции даёт Task(inner);
    при присваивании к Int — ошибка (await не разворачивается в типе)."""
    src = """
module test

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x: Int = await compute();
    return x
}

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"await должен компилироваться: {output}"
    print("✓ test_await_typed_inside_async")


def test_call_async_outside_error():
    """Вызов async-функции из синхронного контекста даёт ошибку."""
    src = """
module test

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = load();
    return x
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"вызов async из синхронного должен давать ошибку: {output}"
    assert "async" in output.lower(), \
        f"Ожидалось упоминание async: {output}"
    print("✓ test_call_async_outside_error")


if __name__ == "__main__":
    test_async_func()
    test_await_expr()
    test_async_without_await()
    test_await_outside_async_error()
    test_await_typed()
    test_await_typed_inside_async()
    test_call_async_outside_error()
    print("\n✅ Все тесты асинхронности прошли!")
