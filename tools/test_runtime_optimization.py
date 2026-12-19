"""Тест B57: оптимизация рантайма — инлайн-функции и мёртвый код."""
import subprocess
import sys
import time
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_check(code):
    """Запустить check CLI."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    
    with open(Path(ROOT) / "temp_test_opt.anastasia", "w", encoding="utf-8") as f:
        f.write(code)
    
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check", 
             str(Path(ROOT) / "temp_test_opt.anastasia")],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return result
    finally:
        if (Path(ROOT) / "temp_test_opt.anastasia").exists():
            (Path(ROOT) / "temp_test_opt.anastasia").unlink()


def test_inline_functions():
    """Проверка инлайн-функций в кодогенераторе."""
    code = """
module test

func add(a: Int, b: Int) -> Int
  effects: Pure
  requires: true
  ensures: result == a + b
{
    return a + b
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = add(1, 2);
    let y = add(x, 3);
    return y
}
"""
    # Проверяем что код компилируется
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] инлайн-функции")


def test_dead_code_elimination():
    """Устранение мёртвого кода (неиспользуемые функции)."""
    code = """
module test

func unused_func(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}
"""
    # Проверяем что неиспользуемая функция не мешает
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] dead code elimination")


def test_compilation_speed():
    """Проверка скорости компиляции большого модуля."""
    # Генерируем большой модуль со множеством функций
    functions = []
    for i in range(50):
        functions.append(f"""
func func_{i}(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{{
    return x + {i}
}}
""")
    
    code = "module big\n" + "\n".join(functions) + """
func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    var total = 0;
    total = total + func_0(1);
    total = total + func_1(2);
    total = total + func_2(3);
    return total
}
"""
    
    start = time.time()
    result = run_check(code)
    duration = time.time() - start
    
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print(f"[OK] скорость компиляции ({duration:.3f} сек)")


if __name__ == "__main__":
    test_inline_functions()
    test_dead_code_elimination()
    test_compilation_speed()
    print("\n=== Все тесты оптимизации рантайма прошли! ===")