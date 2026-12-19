# -*- coding: utf-8 -*-
"""Тесты верификатора со встроенными функциями (B36)."""

import os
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
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-m", "anastasia.cli", "verify", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Ошибка верификации: {proc.stderr}")
        return proc.stdout.strip()


def test_builtin_map():
    """Верификация с map."""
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
    assert "доказано 1" in result, f"Ожидалось доказательство, получено: {result}"
    print("✓ test_builtin_map")


def test_builtin_filter():
    """Верификация с filter."""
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
    assert "доказано 1" in result, f"Ожидалось доказательство, получено: {result}"
    print("✓ test_builtin_filter")


def test_builtin_fold():
    """Верификация с fold."""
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
    assert "доказано 1" in result, f"Ожидалось доказательство, получено: {result}"
    print("✓ test_builtin_fold")


if __name__ == "__main__":
    test_builtin_map()
    test_builtin_filter()
    test_builtin_fold()
    print("\n✅ Все тесты верификатора со встроенными функциями прошли!")