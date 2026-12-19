# -*- coding: utf-8 -*-
"""Тесты рантайма трейтов (B39)."""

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
            [sys.executable, "-m", "anastasia.cli", "run", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Ошибка выполнения: {proc.stderr}")
        return proc.stdout.strip()


def test_trait_predicate():
    """Вызов предиката трейта."""
    src = """
module test

trait Eq {
  predicate equals(self, other) { self == other }
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let a = 42;
    let b = 42;
    if equals(a, b) {
        return 1;
    }
    return 0;
}
"""
    result = run_anastasia(src)
    assert result == "1", f"Ожидалось 1, получено {result}"
    print("✓ test_trait_predicate")


if __name__ == "__main__":
    test_trait_predicate()
    print("\n✅ Все тесты рантайма трейтов прошли!")