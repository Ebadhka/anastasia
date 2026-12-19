"""Тесты интеграции async-функций с верификатором и обработки ошибок."""
import sys
sys.path.insert(0, '.')

from anastasia.verifier import verify_module, VerificationError
from anastasia.parser import parse
from anastasia.lexer import tokenize


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_async_with_preconditions():
    """Async-функции с предусловиями."""
    source = '''
module test

async func async_check(x: Int) -> Int
  effects: IO
  requires: x > 0
  ensures: result > 0
{
    return x * 2
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Функция должна быть проверена
    assert len(result) >= 1
    
    print("✓ Тест async с предусловиями пройден")


def test_async_with_postconditions():
    """Async-функции с постусловиями."""
    source = '''
module test

async func async_post(x: Int) -> Int
  effects: IO
  requires: true
  ensures: result >= x
{
    return x + 1
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Функция должна быть проверена
    assert len(result) >= 1
    
    print("✓ Тест async с постусловиями пройден")


def test_async_complex_expressions():
    """Async-функции со сложными выражениями."""
    source = '''
module test

async func complex_async(a: Int, b: Int) -> Int
  effects: IO
  requires: a > 0 and b > 0
  ensures: result > 0
{
    let sum = a + b;
    let product = a * b;
    return sum + product
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Функция должна быть проверена
    assert len(result) >= 1
    
    print("✓ Тест async со сложными выражениями пройден")


def test_multiple_async_awaits():
    """Несколько await-вызовов в одной функции."""
    source = '''
module test

async func first_val() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 1
}

async func second_val() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 2
}

async func combine() -> Int
  effects: IO
  requires: true
  ensures: true
{
    let a = await first_val();
    let b = await second_val();
    let c = await first_val();
    return a + b + c
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Все функции должны быть проверены
    assert len(result) >= 3
    
    print("✓ Тест множественных await пройден")


def main():
    test_async_with_preconditions()
    test_async_with_postconditions()
    test_async_complex_expressions()
    test_multiple_async_awaits()
    print("\n✅ Все тесты интеграции с верификатором прошли!")


if __name__ == "__main__":
    main()