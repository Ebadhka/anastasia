# -*- coding: utf-8 -*-
"""Тесты имплементаций трейтов: базовые типы разрешены, неизвестные — нет."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def compile_axiom(src: str) -> tuple[bool, str]:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.axiom"
        src_path.write_text(src, encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-m", "axiomc.cli", "check", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return proc.returncode == 0, proc.stdout + proc.stderr


def test_impl_on_base_type():
    """Имплементация трейта для базового типа компилируется."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { self == other }
}

impl Eq for Int {
  predicate equals(self, other) { self == other }
}
"""
    ok, output = compile_axiom(src)
    assert ok, f"Базовый тип должен компилироваться: {output}"
    print("✓ test_impl_on_base_type")


def test_impl_on_unknown_type():
    """Имплементация трейта для неизвестного типа даёт ошибку."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { self == other }
}

impl Eq for UnknownType {
  predicate equals(self, other) { self == other }
}
"""
    ok, output = compile_axiom(src)
    assert not ok, f"Неизвестный тип должен давать ошибку: {output}"
    assert "UnknownType" in output, f"Ошибочное сообщение: {output}"
    print("✓ test_impl_on_unknown_type")


if __name__ == "__main__":
    test_impl_on_base_type()
    test_impl_on_unknown_type()
    print("\n✅ Все тесты имплементаций прошли!")