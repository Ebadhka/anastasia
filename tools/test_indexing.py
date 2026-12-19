"""Тест индексации: Vec и String, позитив + выход за границы.

Прогоняет examples/indexing.anastasia (Vec) и examples/indexing_str.anastasia
(String) через VM; Vec дополнительно сверяется с Rust-бэкендом.
Отдельно проверяет, что выход за границы даёт ошибку времени выполнения.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, r"C:\Users\user\Desktop\OP")

from anastasia.lexer import tokenize
from anastasia.parser import parse, ParseError
from anastasia.typer import check_module
from anastasia.vm import AnastasiaError, interpret
from anastasia.rust import transpile

ROOT = Path(r"C:\Users\user\Desktop\OP")


def load_anastasia(path: Path):
    src = path.read_text(encoding="utf-8")
    res = tokenize(src)
    if res.errors:
        raise SystemExit(f"lex errors: {res.errors}")
    return parse(res.tokens, src)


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


def test_vec() -> bool:
    module = load_anastasia(ROOT / "examples" / "indexing.anastasia")
    rust_src = transpile(module)
    print("=== сгенерированный Rust (фрагменты с vec![...]) ===")
    for line in rust_src.splitlines():
        if "vec!" in line:
            print(line)
    expected = vm_output(module)
    actual = rust_output(rust_src)
    print(f"VM:    {expected!r}")
    print(f"Rust:  {actual!r}")
    if expected != actual:
        raise SystemExit("FAIL: расхождение вывода VM и Rust")
    if expected != "40":
        raise SystemExit(f"FAIL: ожидаемый результат 40, получен {expected!r}")
    print("PASS: индексация Vec — VM == Rust == 40")
    return True


def test_string() -> bool:
    module = load_anastasia(ROOT / "examples" / "indexing_str.anastasia")
    expected = vm_output(module)
    print(f"VM (String index): {expected!r}")
    if expected != "a":
        raise SystemExit(f"FAIL: ожидаемый символ 'a', получен {expected!r}")
    print("PASS: индексация String — VM вернула 'a'")
    return True


def test_out_of_bounds() -> bool:
    src = (
        "module oob\n"
        "func main() -> Int\n"
        "  effects: Pure\n"
        "{\n"
        "    let xs: Vec<Int> = [1, 2, 3]\n"
        "    return xs[9]\n"
        "}\n"
    )
    module = load_source(src)
    try:
        interpret(module)
    except AnastasiaError as e:
        print(f"PASS: выход за границы отклонён: {e}")
        return True
    raise SystemExit("FAIL: выход за границы не привёл к ошибке")


def main() -> int:
    test_vec()
    test_string()
    test_out_of_bounds()
    print("ИТОГ: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())