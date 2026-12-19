# -*- coding: utf-8 -*-
"""Тесты компиляции трейтов (B40)."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def compile_anastasia(src: str) -> tuple[bool, str]:
    """Скомпилировать Anastasia-код."""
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


def test_trait_compilation():
    """Трейт компилируется."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { self == other }
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Не компилируется: {output}"
    print("✓ test_trait_compilation")


def test_trait_predicate_body():
    """Тело предиката компилируется."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { self == other }
  predicate not_equals(self, other) { !(self == other) }
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Не компилируется: {output}"
    print("✓ test_trait_predicate_body")


def test_trait_verify():
    """Верификация с предикатами трейтов проходит."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { self == other }
}

func test_eq(a: Int, b: Int) -> Bool
  effects: Pure
  requires: true
  ensures: true
{
    return equals(a, b)
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}
"""
    ok, output = compile_anastasia(src)
    assert ok, f"Не компилируется: {output}"
    print("✓ test_trait_verify (компиляция)")


if __name__ == "__main__":
    test_trait_compilation()
    test_trait_predicate_body()
    test_trait_verify()
    print("\n✅ Все тесты компиляции трейтов прошли!")