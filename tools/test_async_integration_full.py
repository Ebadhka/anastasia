"""Интеграционные тесты полного цикла компиляции с async-функциями."""
import sys
import os
import tempfile
import subprocess
from pathlib import Path
sys.path.insert(0, '.')

from anastasia.parser import parse
from anastasia.lexer import tokenize
from anastasia.rust import transpile
from anastasia.vm import interpret


ROOT = Path(__file__).resolve().parent.parent


def compile_anastasia(src: str) -> tuple[bool, str]:
    """Компилирует Anastasia-модуль и возвращает (успех, вывод)."""
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "test.anastasia"
        src_path.write_text(src, encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-m", "anastasia.cli", "check", str(src_path)],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env,
        )
        return proc.returncode == 0, proc.stdout + proc.stderr


def test_full_async_compile():
    """Полный цикл компиляции async-модуля."""
    source = '''
module test

async func fetch_data() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 42
}

func main() -> Unit
  effects: Pure
  requires: true
  ensures: true
{
    return
}
'''
    ok, output = compile_anastasia(source)
    assert ok, f"Async модуль должен компилироваться: {output}"
    print("✓ Тест полного цикла компиляции async пройден")


def test_async_with_verifier():
    """Async-функции с верификатором контрактов."""
    source = '''
module test

async func check_value(x: Int) -> Int
  effects: IO
  requires: x > 0
  ensures: result > 0
{
    return x * 2
}
'''
    ok, output = compile_anastasia(source)
    assert ok, f"Async с верификатором должен компилироваться: {output}"
    print("✓ Тест async с верификатором пройден")


def test_parse_and_transpile_async():
    """Парсинг и транспиляция async-кода."""
    source = '''
module test

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 100
}
'''
    lex_result = tokenize(source)
    if hasattr(lex_result, 'errors') and lex_result.errors:
        raise ValueError(f"Лексер ошибки: {lex_result.errors}")
    
    module = parse(lex_result.tokens, source)
    rust_code = transpile(module)
    
    assert "async fn load" in rust_code
    print("✓ Тест парсинга и транспиляции async пройден")


def test_vm_execution_async():
    """Выполнение async-кода в VM."""
    source = '''
module test

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 10
}

async func run() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = await compute();
    return x + 5
}
'''
    lex_result = tokenize(source)
    module = parse(lex_result.tokens, source)
    result = interpret(module, "run")
    
    assert result == 15
    print("✓ Тест выполнения VM async пройден")


def main():
    test_full_async_compile()
    test_async_with_verifier()
    test_parse_and_transpile_async()
    test_vm_execution_async()
    print("\n✅ Все интеграционные тесты прошли!")


if __name__ == "__main__":
    main()