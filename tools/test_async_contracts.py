"""Тест B56: асинхронные инварианты циклов и Task-типы в контрактах."""
import subprocess
import sys

def run_check(code):
    """Запустить check CLI."""
    import os
    from pathlib import Path
    
    ROOT = Path(__file__).resolve().parent.parent
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    
    with open(Path(ROOT) / "temp_test_anastasia.anastasia", "w", encoding="utf-8") as f:
        f.write(code)
    
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check", 
             str(Path(ROOT) / "temp_test_anastasia.anastasia")],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return result
    finally:
        if (Path(ROOT) / "temp_test_anastasia.anastasia").exists():
            (Path(ROOT) / "temp_test_anastasia.anastasia").unlink()


def test_async_with_contracts():
    """Асинхронная функция с контрактами."""
    code = """
module test

func load(url: Str) -> Str
  effects: Pure
  requires: true
  ensures: result != ""
{
    return "data"
}

async func fetch(url: Str) -> Str
  effects: Pure
  requires: url != ""
  ensures: result != ""
{
    let data = await load(url);
    return data
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] async с контрактами")


def test_async_await_chain():
    """Цепочка await внутри async-функции."""
    code = """
module test

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return compute()
}

async func fetch() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let task = load();
    return await task
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] цепочка await")


def test_async_loop_invariant():
    """Асинхронный цикл с инвариантом."""
    code = """
module test

async func sum_loop(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    var acc = 0;
    var i = 0;
    while (i < n) invariant(i >= 0 and acc >= 0)
    {
        acc = acc + 1;
        i = i + 1;
    }
    return acc
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] async цикл с инвариантом")


if __name__ == "__main__":
    test_async_with_contracts()
    test_async_await_chain()
    test_async_loop_invariant()
    print("\n=== Все тесты async-контрактов прошли! ===")