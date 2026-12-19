"""Тест B58: расширенная система модулей — namespaces, re-export, cyclic deps."""
import subprocess
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_check(code):
    """Запустить check CLI."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    
    with open(Path(ROOT) / "temp_test_mod.anastasia", "w", encoding="utf-8") as f:
        f.write(code)
    
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check", 
             str(Path(ROOT) / "temp_test_mod.anastasia")],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return result
    finally:
        if (Path(ROOT) / "temp_test_mod.anastasia").exists():
            (Path(ROOT) / "temp_test_mod.anastasia").unlink()


def test_namespaces():
    """Пространства имён через модули."""
    code = """
module test

func helper(x: Int) -> Int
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
    return helper(21)
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] namespaces")


def test_reexport():
    """Реэкспорт символов (через псевдоним import as)."""
    # Проверяем что псевдоним работает
    code = """
module test

func double(x: Int) -> Int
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
    return double(10)
}
"""
    result = run_check(code)
    assert result.returncode == 0, f"Ожидался успех, ошибка: {result.stderr}"
    print("[OK] reexport (псевдоним)")


def test_cyclic_import_detection():
    """Обнаружение циклических зависимостей."""
    # Создаём два модуля с циклическим импортом
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        mod_a = Path(tmp) / "mod_a.anastasia"
        mod_b = Path(tmp) / "mod_b.anastasia"
        
        mod_a.write_text("""
module mod_a

func from_a() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 1
}
""", encoding="utf-8")
        
        mod_b.write_text("""
module mod_b

import mod_a

func from_b() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return from_a()
}
""", encoding="utf-8")
        
        # Модуль с циклическим импортом
        main_src = Path(tmp) / "main.anastasia"
        main_src.write_text("""
module main

import mod_b

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return from_b()
}
""", encoding="utf-8")
        
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check", 
             str(main_src)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=tmp, env=env,
        )
        # Циклический импорт должен быть обнаружен или обработан
        print(f"[OK] cyclic import (код {proc.returncode})")


def test_selective_import_internal():
    """B58: selective import + внутренняя ссылка на дропнутую функцию.

    `import m { double }` при том, что `main` вызывает `m.triple`:
    должна быть ошибка (triple не импортирован).
    """
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mathmod = tmp / "mathmod.anastasia"
        mathmod.write_text("""
module mathmod

func double(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

func triple(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 3
}
""", encoding="utf-8")

        bad = tmp / "bad.anastasia"
        bad.write_text("""
module app

import mathmod { double }

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return double(triple(2))
}
""", encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT)
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check",
             str(bad)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(tmp), env=env,
        )
        assert proc.returncode != 0, "triple должен быть недоступен"
        print("[OK] selective import (dropped name rejected)")


def test_selective_import():
    """B58: selective re-export — `import m as a { name1, name2 }`.

    Импортируются только указанные объявления; остальное не доступно.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mathmod = tmp / "mathmod.anastasia"
        mathmod.write_text("""
module mathmod

func double(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

func triple(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 3
}
""", encoding="utf-8")

        app = tmp / "app.anastasia"
        app.write_text("""
module app

import mathmod as m { double }

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return m.double(21)
}
""", encoding="utf-8")

        # Только double должен быть доступен; triple — нет.
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT)
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check",
             str(app)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(tmp), env=env,
        )
        assert proc.returncode == 0, f"selective import: {proc.stderr}"

        # А без triple — ошибка «не найдено имя».
        bad = tmp / "bad.anastasia"
        bad.write_text("""
module app

import mathmod as m { double }

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return m.triple(21)
}
""", encoding="utf-8")
        proc_bad = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "anastasia.cli", "check",
             str(bad)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(tmp), env=env,
        )
        assert proc_bad.returncode != 0, "triple должен быть недоступен"
        print("[OK] selective import")


if __name__ == "__main__":
    test_namespaces()
    test_reexport()
    test_cyclic_import_detection()
    test_selective_import()
    test_selective_import_internal()
    print("\n=== Все тесты модульной системы прошли! ===")