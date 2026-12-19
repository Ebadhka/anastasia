# -*- coding: utf-8 -*-
"""Тесты стандартной библиотеки: методы Vec, Option, Result."""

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


def test_vec_methods():
    """Проверить методы Vec."""
    src = """
module test_vec

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let v: Vec<Int> = [1, 2, 3]
    let len: Int = v.len()
    return len
}
"""
    result = run_anastasia(src)
    assert result == "3", f"Ожидалось 3, получено {result}"
    print("✓ test_vec_methods")


def test_option_some():
    """Проверить Option::Some."""
    src = """
module test_option

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let opt: Option<Int> = Some(42)
    let value: Int = opt.unwrap_or(0)
    return value
}
"""
    result = run_anastasia(src)
    assert result == "42", f"Ожидалось 42, получено {result}"
    print("✓ test_option_some")


def test_option_none():
    """Проверить Option::None."""
    src = """
module test_option

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let opt: Option<Int> = None
    let value: Int = opt.unwrap_or(99)
    return value
}
"""
    result = run_anastasia(src)
    assert result == "99", f"Ожидалось 99, получено {result}"
    print("✓ test_option_none")


def test_result_ok():
    """Проверить Result::Ok."""
    src = """
module test_result

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let res: Result<Int, Str> = Ok(42)
    let value: Int = res.unwrap_or(0)
    return value
}
"""
    result = run_anastasia(src)
    assert result == "42", f"Ожидалось 42, получено {result}"
    print("✓ test_result_ok")


def test_result_err():
    """Проверить Result::Err."""
    src = """
module test_result

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let res: Result<Int, Str> = Err("ошибка")
    let value: Int = res.unwrap_or(-1)
    return value
}
"""
    result = run_anastasia(src)
    assert result == "-1", f"Ожидалось -1, получено {result}"
    print("✓ test_result_err")


if __name__ == "__main__":
    test_vec_methods()
    test_option_some()
    test_option_none()
    test_result_ok()
    test_result_err()
    print("\n✅ Все тесты стандартной библиотеки прошли!")
