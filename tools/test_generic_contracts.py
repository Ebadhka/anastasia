"""Тест B55: generic-функции в контрактах и проверка типов."""
import subprocess
import sys

def run_check(code):
    """Запустить check CLI."""
    import os
    from pathlib import Path
    
    ROOT = Path(__file__).resolve().parent.parent
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    
    with open(Path(ROOT) / "temp_test.anastasia", "w", encoding="utf-8") as f:
        f.write(code)
    
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check", 
             str(Path(ROOT) / "temp_test.anastasia")],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return result
    finally:
        Path(ROOT) / "temp_test.anastasia"
        if (Path(ROOT) / "temp_test.anastasia").exists():
            (Path(ROOT) / "temp_test.anastasia").unlink()


def test_generic_function():
    """Generic-функция с контрактом type_params."""
    code = """
func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: result == x
{
    return x
}

func test_generic_call() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = identity(42);
    return x
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] generic-функция с контрактом")


def test_generic_multiple_params():
    """Generic-функция с несколькими типами."""
    code = """
func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func test_multiple() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let a = identity(1);
    let b = identity(42);
    return a + b
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] generic с несколькими типами")


def test_generic_wrong_type():
    """Generic-функция с неверным типом."""
    code = """
func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: result == x
{
    return x
}

func test_wrong_type() -> String
  effects: Pure
  requires: true
  ensures: true
{
    let x = identity(42);  // Int вместо T
    return x
}
"""
    result = run_check(code)
    assert result.returncode != 0, "Ожидалась ошибка типа"
    print("[OK] generic с неверным типом отклонён")


def test_generic_nested():
    """Вложенная generic-функция."""
    code = """
func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func test_nested() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let a = identity(42);
    let b = identity(a);
    return b
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] вложенная generic-функция")


if __name__ == "__main__":
    test_generic_function()
    test_generic_multiple_params()
    test_generic_wrong_type()
    test_generic_nested()
    print("\n=== Все тесты generic-контрактов прошли! ===")