# -*- coding: utf-8 -*-
"""Тесты лямбд (B34)."""

import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_anastasia(src: str) -> str:
    """Запустить Anastasia-код и вернуть результат."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.anastasia"
        src_path.write_text(src, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "anastasia.cli", "run", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Ошибка выполнения: {proc.stderr}")
        return proc.stdout.strip()


def test_simple_lambda():
    """Простая лямбда с одним параметром."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let f = fn(x: Int) -> Int { x + 1 }
    return f(5)
}
"""
    result = run_anastasia(src)
    assert result == "6", f"Ожидалось 6, получено {result}"
    print("✓ test_simple_lambda")


def test_lambda_two_params():
    """Лямбда с двумя параметрами."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let add = fn(x: Int, y: Int) -> Int { x + y }
    return add(3, 4)
}
"""
    result = run_anastasia(src)
    assert result == "7", f"Ожидалось 7, получено {result}"
    print("✓ test_lambda_two_params")


def test_lambda_capture():
    """Лямбда с захватом переменной."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let y: Int = 10
    let f = fn(x: Int) -> Int { x + y }
    return f(5)
}
"""
    result = run_anastasia(src)
    assert result == "15", f"Ожидалось 15, получено {result}"
    print("✓ test_lambda_capture")


def test_map():
    """map: применяет функцию к каждому элементу."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let nums: Vec<Int> = [1, 2, 3];
    let doubled = map(nums, fn(x: Int) -> Int { x * 2 });
    return len(doubled);
}
"""
    result = run_anastasia(src)
    assert result == "3", f"Ожидалось 3, получено {result}"
    print("✓ test_map")


def test_filter():
    """filter: фильтрует по предикату."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let nums: Vec<Int> = [1, 2, 3, 4, 5];
    let evens = filter(nums, fn(x: Int) -> Bool { x % 2 == 0 });
    return len(evens);
}
"""
    result = run_anastasia(src)
    assert result == "2", f"Ожидалось 2, получено {result}"
    print("✓ test_filter")


def test_fold():
    """fold: сворачивает список."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let nums: Vec<Int> = [1, 2, 3, 4, 5];
    let sum = fold(nums, 0, fn(acc: Int, x: Int) -> Int { acc + x });
    return sum;
}
"""
    result = run_anastasia(src)
    assert result == "15", f"Ожидалось 15, получено {result}"
    print("✓ test_fold")


def check_lambda(src: str) -> None:
    """Проверить тайпчекер Anastasia-кода."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.anastasia"
        src_path.write_text(src, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "anastasia.cli", "check", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Ошибка проверки: {proc.stderr}")


def test_lambda_typecheck():
    """Тайпчекер проверяет лямбды."""
    src = """
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let f = fn(x: Int) -> Int { x + 1 };
    return f(5);
}
"""
    check_lambda(src)
    print("✓ test_lambda_typecheck")


if __name__ == "__main__":
    test_simple_lambda()
    test_lambda_two_params()
    test_lambda_capture()
    test_map()
    test_filter()
    test_fold()
    test_lambda_typecheck()
    print("\n✅ Все тесты лямбд прошли!")
