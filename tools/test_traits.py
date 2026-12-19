# -*- coding: utf-8 -*-
"""Тесты трейтов (B37)."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def parse_anastasia(src: str) -> bool:
    """Проверить, что Anastasia-код парсится без ошибок."""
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
        return proc.returncode == 0


def test_trait_declaration():
    """Объявление трейта."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { true }
}
"""
    assert parse_anastasia(src), "Не удалось распарсить трейт"
    print("✓ test_trait_declaration")


def test_trait_with_invariant():
    """Трейт с инвариантом (до тела)."""
    src = """
module test

trait Eq invariant self == self {
  predicate equals(self, other) { true }
}
"""
    assert parse_anastasia(src), "Не удалось распарсить трейт с инвариантом"
    print("✓ test_trait_with_invariant")


def test_multiple_predicates():
    """Несколько предикатов в трейте."""
    src = """
module test

trait Ord {
  predicate less(self, other) { self < other }
  predicate greater(self, other) { self > other }
}
"""
    assert parse_anastasia(src), "Не удалось распарсить трейт с несколькими предикатами"
    print("✓ test_multiple_predicates")


if __name__ == "__main__":
    test_trait_declaration()
    test_trait_with_invariant()
    test_multiple_predicates()
    print("\n✅ Все тесты трейтов прошли!")