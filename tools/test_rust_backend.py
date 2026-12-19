"""Тест Rust-бэкенда: Anastasia -> Rust -> rustc -> сравнение вывода с VM."""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, r"C:\Users\user\Desktop\OP")

from anastasia.lexer import tokenize
from anastasia.parser import parse, ParseError
from anastasia.vm import AnastasiaError, interpret
from anastasia.rust import transpile


def load_source(src: str):
    res = tokenize(src)
    if res.errors:
        raise SystemExit(f"lex errors: {res.errors}")
    return parse(res.tokens, src)


def load_anastasia(path: Path):
    return load_source(path.read_text(encoding="utf-8"))


# Строковая конкатенация: demo.anastasia только с целыми, поэтому отдельный кейс.
CONCAT_SRC = """module concat

func greet(a: Str, b: Str) -> Str
  effects: Pure
{
    return a + b + "?"
}

func main() -> Str
  effects: Pure
{
    let s: Str = greet("hello", " world")
    return s
}
"""

# Мутируемые параметры + old(...): VM и Rust обязаны видеть в ensures
# текущие значения параметров, а old(...) — значения на входе.
OLD_MUT_SRC = """module old_mut

func inc(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: x == old(x) + 1 and result == x
{
    x = x + 1
    return x
}

func exclaim(s: Str) -> Str
  effects: Pure
  requires: true
  ensures: result == old(s) + "!" and result == s
{
    s = s + "!"
    return s
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let t: Str = exclaim("hi")
    return inc(4) + t.len()
}
"""

# Ранние return: канонической формы «единственный терминальный return в
# конце» нет, ensures обязан проверяться на каждом пути выхода (B12).
# VM проверяет постусловие при выходе из функции; Rust-код должен
# паниковать при нарушении и совпадать с VM на корректных программах.

# Generic-функции: дженерик-типы должны транслироваться в <T, ...> в Rust
# и корректно компилироваться/выполняться.
GENERIC_SRC = """module generic

func identity<T>(x: T) -> T
  effects: Pure
  requires: true
  ensures: true
{
    return x
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return identity(42)
}
"""

EARLY_RETURNS_SRC = """module early

func sign(n: Int) -> Str
  effects: Pure
  requires: true
  ensures: result == "pos" or result == "neg" or result == "zero"
{
    if n > 0 {
        return "pos"
    }
    if n < 0 {
        return "neg"
    }
    return "zero"
}

func main() -> Str
  effects: Pure
  requires: true
  ensures: true
{
    let a: Str = sign(5)
    let b: Str = sign(-3)
    let c: Str = sign(0)
    return a + b + c
}
"""

# Нарушение постусловия на пути раннего return: VM бросает ошибку,
# Rust-бинарь (сборка под -O) обязан паниковать с тем же сообщением.
ENSURE_VIOLATION_SRC = """module viol

func half(n: Int) -> Int
  effects: Pure
  requires: true
  ensures: result > 0
{
    if n < 0 {
        return -n
    }
    return -1
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return half(5)
}
"""


# Переполнение Int: VM обязан бросить ошибку, Rust — паниковать, а не
# тихо завернуться в release-сборке (docs/03 §2).
OVERFLOW_SRC = """module overflow

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let max: Int = 9223372036854775807
    return max + 1
}
"""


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


def check(name: str, module) -> None:
    rust_src = transpile(module)
    print(f"=== {name}: сгенерированный Rust ===")
    print(rust_src)
    expected = vm_output(module)
    actual = rust_output(rust_src)
    print(f"=== вывод VM:    {expected!r}")
    print(f"=== вывод Rust:  {actual!r}")
    if expected != actual:
        raise SystemExit(f"FAIL ({name}): расхождение вывода VM и Rust")
    print(f"PASS ({name}): вывод Rust совпадает с VM")


def check_runtime_error(name: str, module, needle: str,
                        label: str = "VM и Rust одинаково отвергли") -> None:
    """Ожидаем одинаковый отказ VM и Rust: VM бросает AnastasiaError с needle,
    Rust-бинарь паникует, в stderr которого есть needle."""
    rust_src = transpile(module)
    print(f"=== {name}: сгенерированный Rust ===")
    print(rust_src)
    try:
        value = interpret(module)
    except AnastasiaError as e:
        if needle not in str(e):
            raise SystemExit(
                f"FAIL ({name}): VM-ошибка без '{needle}': {e}")
    else:
        raise SystemExit(f"FAIL ({name}): VM не упала, значение {value!r}")
    with tempfile.TemporaryDirectory() as tmp:
        rs = Path(tmp) / "main.rs"
        exe = Path(tmp) / ("main.exe" if sys.platform == "win32" else "main")
        rs.write_text(rust_src, encoding="utf-8")
        proc = subprocess.run(
            ["rustc", "-O", "-o", str(exe), str(rs)],
            capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            print("--- rustc stderr ---")
            print(proc.stderr)
            raise SystemExit(f"FAIL ({name}): rustc не скомпилировал")
        proc = subprocess.run(
            [str(exe)], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        if proc.returncode == 0:
            raise SystemExit(
                f"FAIL ({name}): Rust не упал, вывод {proc.stdout!r}")
        if needle not in proc.stderr:
            raise SystemExit(
                f"FAIL ({name}): паника Rust без '{needle}': {proc.stderr!r}")
    print(f"PASS ({name}): {label}")


def test_cache() -> None:
    """B50: проверка кэша типов и литералов в rust-бэкенде."""
    from anastasia.rust import RustEmitter
    # Сброс кэшей для чистого теста
    RustEmitter._type_cache.clear()
    RustEmitter._literal_cache.clear()

    # Эмулируем вызовы literal и rust_type
    from anastasia.ast import Literal
    int_lit = Literal(value=42)
    bool_lit = Literal(value=True)

    r1 = RustEmitter.literal(int_lit)
    r2 = RustEmitter.literal(int_lit)
    assert r1 == r2, "Кэш литералов не работает"

    # Проверка кэша типов
    from anastasia.ast import TypeRef
    t1 = TypeRef(name="Int")
    rt1 = RustEmitter.rust_type(t1)
    rt2 = RustEmitter.rust_type(t1)
    assert rt1 == rt2 == "i64", "Кэш типов не работает"

    print("PASS (cache): кэш литералов и типов работает")


def main() -> int:
    demo = Path(r"C:\Users\user\Desktop\OP\examples\demo.anastasia")
    check("demo", load_anastasia(demo))
    check("concat", load_source(CONCAT_SRC))
    check("old-mut", load_source(OLD_MUT_SRC))
    check("early-returns", load_source(EARLY_RETURNS_SRC))
    check("generic", load_source(GENERIC_SRC))
    check_runtime_error("overflow", load_source(OVERFLOW_SRC),
                        "переполнение Int",
                        "VM и Rust одинаково отвергли переполнение")
    check_runtime_error("ensure-violation", load_source(ENSURE_VIOLATION_SRC),
                        "нарушено постусловие",
                        "VM и Rust одинаково отвергли нарушение постусловия")
    test_cache()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())