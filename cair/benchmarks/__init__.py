"""
Бенчмарки для CAIR.

Проверяем, что сгенерированный код корректно работает на реальных данных.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Добавляем корень проекта в путь.
ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from cair.sgg import generate
from cair.cv import verify
from cair.cc import compile_python


def run_test(name: str, text: str, test_data: list, expected: list):
    """Запускает один тест и сравнивает результат."""
    graph = generate(text)
    if graph is None:
        print(f"[FAIL] {name}: не распознано")
        return False

    errors = verify(graph)
    if errors:
        print(f"[FAIL] {name}: верификация не пройдена")
        for e in errors:
            print(f"  {e.line}: {e.message}")
        return False

    code = compile_python(graph)
    try:
        # Исполняем сгенерированный код.
        exec_globals = {}
        exec(code, exec_globals)
        func_name = [k for k in exec_globals if not k.startswith("_")][0]
        func = exec_globals[func_name]
        result = func(test_data)
    except Exception as e:
        print(f"[FAIL] {name}: ошибка исполнения: {e}")
        return False

    if result != expected:
        print(f"[FAIL] {name}: ожидалось {expected}, получено {result}")
        return False

    print(f"[OK] {name}")
    return True


def main():
    print("Бенчмарки CAIR")
    print("=" * 40)

    all_ok = True

    # Тест 1: find_max
    all_ok &= run_test(
        "find_max",
        "find max in list of numbers",
        [3, 1, 4, 1, 5, 9, 2, 6],
        9
    )

    # Тест 2: filter_even
    all_ok &= run_test(
        "filter_even",
        "filter even numbers",
        [1, 2, 3, 4, 5, 6],
        [2, 4, 6]
    )

    # Тест 3: sum_numbers
    all_ok &= run_test(
        "sum_numbers",
        "sum of numbers",
        [1, 2, 3, 4, 5],
        15
    )

    print("=" * 40)
    if all_ok:
        print("ВСЕ ТЕСТЫ ПРОЙДЕНЫ")
        return 0
    else:
        print("ЕСТЬ ОШИБКИ")
        return 1


if __name__ == "__main__":
    sys.exit(main())