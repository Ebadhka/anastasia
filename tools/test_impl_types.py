# -*- coding: utf-8 -*-
"""Тесты имплементаций трейтов: базовые типы, неизвестные типы, конформ-чек."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def compile_anastasia(src: str) -> tuple[bool, str]:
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
    ok, output = compile_anastasia(src)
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
    ok, output = compile_anastasia(src)
    assert not ok, f"Неизвестный тип должен давать ошибку: {output}"
    assert "UnknownType" in output, f"Ошибочное сообщение: {output}"
    print("✓ test_impl_on_unknown_type")


def test_impl_missing_predicate():
    """Реализация, пропустившая предикат трейта, даёт ошибку."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { true }
  predicate less(self, other) { self < other }
}

impl Eq for Int {
  predicate equals(self, other) { self == other }
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"Пропущенный предикат должен давать ошибку: {output}"
    assert "less" in output, f"Ожидалось упоминание предиката: {output}"
    print("✓ test_impl_missing_predicate")


def test_impl_extra_predicate():
    """Реализация с предикатом вне трейта даёт ошибку."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { true }
}

impl Eq for Int {
  predicate equals(self, other) { self == other }
  predicate extra(self) { self < 5 }
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"Лишний предикат должен давать ошибку: {output}"
    assert "extra" in output, f"Ожидалось упоминание предиката: {output}"
    print("✓ test_impl_extra_predicate")


def test_impl_arity_mismatch():
    """Реализация с неверной арностью предиката даёт ошибку."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { true }
}

impl Eq for Int {
  predicate equals(self) { self == self }
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"Неверная арность должна давать ошибку: {output}"
    assert "арность" in output, f"Ожидалось сообщение об арности: {output}"
    print("✓ test_impl_arity_mismatch")


def test_impl_unknown_field():
    """Обращение к несуществующему полю в теле предиката даёт ошибку."""
    src = """
module test

type Money {
  amount: Int
}

trait Eq {
  predicate equals(self, other) { self == other }
}

impl Eq for Money {
  predicate equals(self, other) { self.bogus == other.bogus }
}
"""
    ok, output = compile_anastasia(src)
    assert not ok, f"Неизвестное поле должно давать ошибку: {output}"
    assert "bogus" in output, f"Ожидалось упоминание поля: {output}"
    print("✓ test_impl_unknown_field")


if __name__ == "__main__":
    test_impl_on_base_type()
    test_impl_on_unknown_type()
    test_impl_missing_predicate()
    test_impl_extra_predicate()
    test_impl_arity_mismatch()
    test_impl_unknown_field()
    print("\n✅ Все тесты имплементаций прошли!")
