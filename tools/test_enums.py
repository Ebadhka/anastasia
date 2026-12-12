"""Тесты enum/struct: Axiom -> VM (эталон) и Axiom -> Rust -> rustc (бэкенд).

Каждый кейс: парсим исходник, исполняем VM, транслируем в Rust, компилируем
rustc'ом и сравниваем вывод с VM. Расхождение или ошибка компиляции — фейл.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from axiomc.lexer import tokenize
from axiomc.parser import parse
from axiomc.vm import AxiomError, interpret
from axiomc.rust import transpile


def load_source(src: str):
    res = tokenize(src)
    if res.errors:
        raise SystemExit(f"lex errors: {res.errors}")
    return parse(res.tokens, src)


def vm_output(module) -> str:
    try:
        return str(interpret(module))
    except AxiomError as e:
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
    while i < n {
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

if __name__ == "__main__":
    check("enum_match", ENUM_SRC)
    check("struct_fields", STRUCT_SRC)
    check("enum_payload", PAYLOAD_SRC)
    check("result_match", RESULT_SRC)
    check("option_match", OPTION_SRC)
    print("ALL OK")
