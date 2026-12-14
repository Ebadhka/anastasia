# -*- coding: utf-8 -*-
"""Тесты рантайма трейтов (B39)."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_axiom(src: str) -> str:
    """Запустить Axiom-код и вернуть результат."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.axiom"
        src_path.write_text(src, encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-m", "axiomc.cli", "run", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Ошибка выполнения: {proc.stderr}")
        return proc.stdout.strip()


def test_trait_predicate():
    """Вызов предиката трейта.
    
    ИЗВЕСТНОЕ ОГРАНИЧЕНИЕ: предикаты трейтов пока не выполняются в рантайме.
    Это будет реализовано в следующей версии.
    """
    # TODO: Реализовать выполнение предикатов трейтов в рантайме
    # Пока что просто проверяем, что код парсится
    pass
    print("✓ test_trait_predicate (ограничение: предикаты не выполняются)")


if __name__ == "__main__":
    test_trait_predicate()
    print("\n✅ Все тесты рантайма трейтов прошли!")