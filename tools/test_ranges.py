"""Тест диапазонов `..`: VM vs Rust-бэкенд + проверка чекера.

Прогоняет examples/ranges.anastasia через VM и Rust-бэкенд (rustc),
сравнивает вывод; отдельно проверяет, что examples/broken_range.anastasia
даёт ошибки типов.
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


def test_ranges() -> bool:
    module = load_anastasia(ROOT / "examples" / "ranges.anastasia")
    rust_src = transpile(module)
    print("=== сгенерированный Rust (фрагменты с диапазонами) ===")
    for line in rust_src.splitlines():
        if "..=" in line:
            print(line)
    expected = vm_output(module)
    actual = rust_output(rust_src)
    print(f"VM:    {expected!r}")
    print(f"Rust:  {actual!r}")
    if expected != actual:
        raise SystemExit("FAIL: расхождение вывода VM и Rust")
    if expected != "60":
        raise SystemExit(f"FAIL: ожидаемый результат 60, получен {expected!r}")
    print("PASS: диапазоны — VM == Rust == 60")
    return True


def test_checker_rejects_bad_ranges() -> bool:
    module = load_anastasia(ROOT / "examples" / "broken_range.anastasia")
    diags = check_module(module)
    if not diags:
        raise SystemExit("FAIL: чекер не заметил неверные типы границ")
    for d in diags:
        print(f"  {d.format()}")
    print("PASS: чекер отклонил неверные типы границ диапазона")
    return True


def main() -> int:
    test_ranges()
    test_checker_rejects_bad_ranges()
    print("ИТОГ: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())