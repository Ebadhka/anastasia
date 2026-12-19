"""Тесты модулей `import`: загрузчик (слияние AST) + сквозной прогон.

Проверяет: слияние двух модулей с qualified-вызовами, псевдоним `as`,
типы и функции из импорта, ошибки (цикл, отсутствующий модуль,
коллизия имён), а также сквозной прогон VM <-> Rust на examples/.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anastasia.loader import ModuleError, load
from anastasia.vm import AnastasiaError, interpret
from anastasia.rust import transpile

ROOT = Path(__file__).resolve().parent.parent


def write_module(tmp: Path, name: str, src: str) -> Path:
    p = tmp / f"{name}.anastasia"
    p.write_text(src, encoding="utf-8")
    return p


def vm_output(module) -> str:
    try:
        return str(interpret(module))
    except AnastasiaError as e:
        raise SystemExit(f"VM error: {e}")


def rust_output(rust_src: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        rs = Path(tmp) / "main.rs"
        exe = Path(tmp) / ("main.exe" if sys.platform == "win32" else "main")
        rs.write_text(rust_src, encoding="utf-8")
        proc = subprocess.run(
            ["rustc", "-O", "-o", str(exe), str(rs)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            print("--- rustc stderr ---")
            print(proc.stderr)
            raise SystemExit("rustc compilation failed")
        proc = subprocess.run([str(exe)], capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"rust binary failed: {proc.stderr}")
        return proc.stdout.strip()


MATH_SRC = """\
module mathmod

func double(x: Int) -> Int
{
  return x * 2
}

func add(a: Int, b: Int) -> Int
{
  return a + b
}
"""


def test_merge_qualified_call() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        write_module(Path(tmp), "mathmod", MATH_SRC)
        main = write_module(Path(tmp), "main", """\
module app

import mathmod

func main() -> Int
{
  return mathmod.add(mathmod.double(20), 2)
}
""")
        module = load(main)
        names = [getattr(d, "name", None) for d in module.decls]
        assert "mathmod__double" in names, names
        assert "mathmod__add" in names, names
        assert "main" in names, names
        out = vm_output(module)
        assert out == "42", out
    print("PASS: слияние модулей — qualified-вызовы, префиксы имён")
    return True


def test_alias() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        write_module(Path(tmp), "mathmod", MATH_SRC)
        main = write_module(Path(tmp), "main", """\
module app

import mathmod as m

func main() -> Int
{
  return m.double(21)
}
""")
        out = vm_output(load(main))
        assert out == "42", out
    print("PASS: псевдоним `import ... as ...`")
    return True


def test_imported_type() -> bool:
    src = """\
module pointmod

type Point {
  x: Int
  y: Int
}

func make() -> Point
{
  return Point { x: 3, y: 4 }
}

func sum(p: Point) -> Int
{
  return p.x + p.y
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        write_module(Path(tmp), "pointmod", src)
        main = write_module(Path(tmp), "main", """\
module app

import pointmod

func main() -> Int
{
  let p: pointmod.Point = pointmod.make()
  return pointmod.sum(p)
}
""")
        out = vm_output(load(main))
        assert out == "7", out
    print("PASS: тип и функции из импорта (struct через qualified-имя)")
    return True


def test_cycle_error() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        write_module(Path(tmp), "a", "module a\n\nimport b\n")
        write_module(Path(tmp), "b", "module b\n\nimport a\n")
        try:
            load(Path(tmp) / "a.anastasia")
        except ModuleError as e:
            assert "cycle" in str(e), str(e)
            print("PASS: цикл импортов отклонён")
            return True
        raise SystemExit("FAIL: цикл импортов не обнаружен")


def test_missing_module_error() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        main = write_module(Path(tmp), "main", "module app\n\nimport nope\n")
        try:
            load(main)
        except ModuleError as e:
            assert "not found" in str(e), str(e)
            print("PASS: отсутствующий модуль отклонён")
            return True
        raise SystemExit("FAIL: отсутствующий модуль не обнаружен")


def test_collision_error() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        write_module(Path(tmp), "a", "module a\n\nfunc add() -> Int\n{\n  return 1\n}\n")
        write_module(Path(tmp), "b", "module b\n\nfunc add() -> Int\n{\n  return 2\n}\n")
        main = write_module(Path(tmp), "main", """\
module app

import a as x
import b as x

func main() -> Int
{
  return x.add()
}
""")
        try:
            load(main)
        except ModuleError as e:
            assert "duplicate" in str(e), str(e)
            print("PASS: конфликт имён после слияния отклонён")
            return True
        raise SystemExit("FAIL: конфликт имён не обнаружен")


def test_end_to_end_vm_rust() -> bool:
    """Склейка examples/main.anastasia -> VM (эталон) vs Rust (бэкенд)."""
    module = load(ROOT / "examples" / "main.anastasia")
    rust_src = transpile(module)
    expected = vm_output(module)
    actual = rust_output(rust_src)
    if expected != actual:
        raise SystemExit(f"FAIL: расхождение VM ({expected!r}) и Rust ({actual!r})")
    print(f"PASS: сквозной прогон examples/ — VM == Rust == {expected!r}")
    return True


def test_selective_import() -> bool:
    """B58: selective re-export — `import m as a { name1, name2 }`."""
    with tempfile.TemporaryDirectory() as tmp:
        write_module(Path(tmp), "mathmod", MATH_SRC)
        main = write_module(Path(tmp), "main", """\
module app

import mathmod as m { double, add }

func main() -> Int
{
  return m.add(m.double(5), 1)
}
""")
        module = load(main)
        # Проверяем, что импортированы только double и add
        names = [getattr(d, "name", None) for d in module.decls]
        assert "m__double" in names, f"double не импортирован: {names}"
        assert "m__add" in names, f"add не импортирован: {names}"
        # main не должен быть переименован
        assert "main" in names, names
        # Выполняем
        out = vm_output(module)
        assert out == "11", out  # double(5)=10, add(10,1)=11
    print("PASS: selective import — только указанные имена")
    return True


def main() -> int:
    test_merge_qualified_call()
    test_alias()
    test_imported_type()
    test_cycle_error()
    test_missing_module_error()
    test_collision_error()
    test_end_to_end_vm_rust()
    test_selective_import()
    print("ИТОГ: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())