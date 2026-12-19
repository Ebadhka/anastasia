"""Тесты enum/struct: Anastasia -> VM (эталон) и Anastasia -> Rust -> rustc (бэкенд).

Каждый кейс: парсим исходник, исполняем VM, транслируем в Rust, компилируем
rustc'ом и сравниваем вывод с VM. Расхождение или ошибка компиляции — фейл.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anastasia.lexer import tokenize
from anastasia.parser import parse
from anastasia.vm import AnastasiaError, interpret
from anastasia.rust import transpile


def load_source(src: str):
    res = tokenize(src)
    if res.errors:
        raise SystemExit(f"lex errors: {res.errors}")
    return parse(res.tokens, src)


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


def check(name: str, src: str) -> None:
    module = load_source(src)
    rust_src = transpile(module)
    expected = vm_output(module)
    actual = rust_output(rust_src)
    print(f"=== {name} ===")
    print(rust_src)
    print(f"=== вывод VM:    {expected!r}")
    print(f"=== вывод Rust:  {actual!r}")
    if expected != actual:
        raise SystemExit(f"FAIL ({name}): расхождение вывода VM и Rust")
    print(f"PASS ({name})")


def check_fail(name: str, src: str) -> None:
    """Ожидаем отказ и от VM, и от Rust-бинаря (нарушение инварианта типа).

    VM бросает AnastasiaError при создании некорректного значения; Rust-бинарь
    паникует на assert! в сгенерированном конструкторе `new` (паритет
    рантайм-проверки инварианта). Компиляция при этом обязана пройти.
    """
    module = load_source(src)
    rust_src = transpile(module)
    print(f"=== {name} ===")
    print(rust_src)
    try:
        value = interpret(module)
    except AnastasiaError as e:
        print(f"VM ожидаемо упала: {e}")
    else:
        raise SystemExit(f"FAIL ({name}): VM не упала, значение {value!r}")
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
            raise SystemExit(f"FAIL ({name}): rustc не скомпилировал")
        proc = subprocess.run([str(exe)], capture_output=True, text=True)
        if proc.returncode == 0:
            raise SystemExit(f"FAIL ({name}): Rust-бинарь не упал")
        print(f"Rust ожидаемо запаниковал (код {proc.returncode})")
    print(f"PASS ({name})")


ENUM_SRC = """module enums

enum Color { Red Green Blue }

func color_name(c: Color) -> Str
{
    let name: Str = match c {
        Red => "red"
        Green => "green"
        Blue => "blue"
    }
    return name
}

func main() -> Str
{
    return color_name(Blue)
}
"""

STRUCT_SRC = """module structs

struct Point { x: Int, y: Int }

func dist_sq(p: Point) -> Int
{
    return p.x * p.x + p.y * p.y
}

func main() -> Int
{
    let p: Point = Point { x: 3, y: 4 }
    return dist_sq(p)
}
"""

PAYLOAD_SRC = """module shapes

enum Shape { Circle(Int) Rect(Int, Int) }

func area(s: Shape) -> Int
{
    return match s {
        Circle(r) => r * r * 3
        Rect(w, h) => w * h
    }
}

func main() -> Int
{
    return area(Circle(2)) + area(Rect(2, 3))
}
"""

RESULT_SRC = """module results

enum Res { Ok(Int) Err(Str) }

func pick(n: Int) -> Res
{
    return match n {
        1 => Ok(10)
        _ => Err("no")
    }
}

func main() -> Int
{
    let r: Res = pick(1)
    return match r {
        Ok(v) => v
        Err(_) => -1
    }
}
"""

OPTION_SRC = """module options

func find_first(xs: Vec<Int>) -> Option<Int>
{
    let n: Int = xs.len()
    var i: Int = 0
    while i < n invariant i >= 0 {
        if xs[i] > 0 {
            return Some(xs[i])
        }
        i = i + 1
    }
    return None
}

func main() -> Int
{
    let xs: Vec<Int> = [-1, 7, 9]
    let found: Option<Int> = find_first(xs)
    return match found {
        Some(v) => v
        None => 0
    }
}
"""

INVARIANT_SRC = """module invariants

type Money invariant cents >= 0 {
    cents: Int
}

func add(a: Money, b: Money) -> Money
{
    return Money { cents: a.cents + b.cents }
}

func main() -> Int
{
    let a: Money = Money { cents: 30 }
    let b: Money = Money { cents: 12 }
    let s: Money = add(a, b)
    return s.cents
}
"""

INVARIANT_VIOLATION_SRC = """module invariant_bad

struct Money invariant cents >= 0 {
    cents: Int
}

func main() -> Int
{
    let m: Money = Money { cents: -5 }
    return m.cents
}
"""

FIELD_ASSIGN_SRC = """module field_assign

type Counter invariant value >= 0 {
    value: Int
}

func bump(c: Counter) -> Int
  ensures: c.value == old(c.value) + 1
{
    c.value = c.value + 1
    return c.value
}

func main() -> Int
{
    var c: Counter = Counter { value: 3 }
    c.value = c.value + 1
    return c.value + bump(Counter { value: 10 })
}
"""

FIELD_MUTATION_VIOLATION_SRC = """module field_bad

type Counter invariant value >= 0 {
    value: Int
}

func main() -> Int
{
    var c: Counter = Counter { value: 0 }
    c.value = -1
    return c.value
}
"""

if __name__ == "__main__":
    check("enum_match", ENUM_SRC)
    check("struct_fields", STRUCT_SRC)
    check("enum_payload", PAYLOAD_SRC)
    check("result_match", RESULT_SRC)
    check("option_match", OPTION_SRC)
    check("struct_invariant", INVARIANT_SRC)
    check_fail("struct_invariant_violation", INVARIANT_VIOLATION_SRC)
    check("field_assign", FIELD_ASSIGN_SRC)
    check_fail("field_mutation_invariant", FIELD_MUTATION_VIOLATION_SRC)
    print("ALL OK")
