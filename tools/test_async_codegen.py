"""Тест генерации Rust-кода для async-функций."""
import sys
sys.path.insert(0, '.')

from anastasia.rust import transpile
from anastasia.parser import parse
from anastasia.lexer import tokenize


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_async_func_codegen():
    """Async-функция генерируется с async ключевым словом."""
    source = '''
module test

async func fetch() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 42
}
'''
    module = parse_source(source)
    rust_code = transpile(module)
    
    # В Rust-коде должно быть async fn
    assert "async fn fetch" in rust_code, \
        f"Ожидалось 'async fn fetch', получено:\n{rust_code}"
    
    print("✓ Тест кодогенерации async функции пройден")


def test_sync_func_no_async():
    """Sync-функция не имеет async префикса."""
    source = '''
module test

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 10
}
'''
    module = parse_source(source)
    rust_code = transpile(module)
    
    # В Rust-коде не должно быть async для sync функции
    assert "async fn compute" not in rust_code, \
        f"Sync функция не должна иметь async:\n{rust_code}"
    assert "fn compute" in rust_code, \
        f"Ожидалось 'fn compute', получено:\n{rust_code}"
    
    print("✓ Тест кодогенерации sync функции пройден")


def test_mixed_async_sync_codegen():
    """Смесь async и sync функций генерируется корректно."""
    source = '''
module test

func helper() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 1
}

async func main_func() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return helper()
}
'''
    module = parse_source(source)
    rust_code = transpile(module)
    
    # helper должна быть sync
    assert "fn helper" in rust_code
    assert "async fn helper" not in rust_code
    
    # main_func должна быть async
    assert "async fn main_func" in rust_code
    
    print("✓ Тест смешанной кодогенерации пройден")


def main():
    test_async_func_codegen()
    test_sync_func_no_async()
    test_mixed_async_sync_codegen()
    print("\n✅ Все тесты кодогенерации прошли!")


if __name__ == "__main__":
    main()