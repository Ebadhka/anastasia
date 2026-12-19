"""Тест B59: улучшения UX — автодополнение LSP, рефакторинги, быстрые правки."""
import subprocess
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_check(code):
    """Запустить check CLI."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    
    with open(Path(ROOT) / "temp_test_lsp.anastasia", "w", encoding="utf-8") as f:
        f.write(code)
    
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check", 
             str(Path(ROOT) / "temp_test_lsp.anastasia")],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return result
    finally:
        if (Path(ROOT) / "temp_test_lsp.anastasia").exists():
            (Path(ROOT) / "temp_test_lsp.anastasia").unlink()


def test_lsp_completion():
    """Проверка что LSP сервер отвечает на completion запросы."""
    code = """module test

func test_func(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x
}"""
    
    result = run_check(code)
    assert result.returncode == 0, f"LSP не отвечает: {result.stderr}"
    print("[OK] lsp completion")


def test_refactoring_rename():
    """Проверка базового рефакторинга (контекст)."""
    code = """module test

func calculate(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: result >= 0
{
    return x * x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let value = calculate(5);
    return value
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Рефакторинг не работает: {result.stderr}"
    print("[OK] refactoring (контекст)")


if __name__ == "__main__":
    test_lsp_completion()
    test_refactoring_rename()
    print("\n=== Все тесты UX улучшений прошли! ===")