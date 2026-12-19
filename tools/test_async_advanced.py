"""Дополнительные тесты для полной проверки async-функциональности."""
import sys
sys.path.insert(0, '.')

from anastasia.verifier import verify_module
from anastasia.parser import parse
from anastasia.lexer import tokenize


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_async_multiple_functions():
    """Множество async-функций работают корректно."""
    source = '''
module test

async func first() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 1
}

async func second() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await first() + 1
}

async func third() -> Int
  effects: IO
  requires: true
  ensures: true
{
    let a = await second();
    let b = await first();
    return a + b
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Все функции должны быть найдены и проверены
    assert len(result) >= 3
    
    print("✓ Тест множественных async функций пройден")


def test_async_with_mixed_functions():
    """Смесь async и sync функций."""
    source = '''
module test

func sync_helper() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 10
}

async func async_main() -> Int
  effects: IO
  requires: true
  ensures: true
{
    let x = sync_helper();
    return x
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Должны быть результаты для обеих функций
    assert len(result) >= 2
    
    print("✓ Тест смешанных функций пройден")


def test_async_await_chain():
    """Цепочка await-вызовов."""
    source = '''
module test

async func level3() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 3
}

async func level2() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await level3() * 2
}

async func level1() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await level2() + 1
}
'''
    module = parse_source(source)
    result = verify_module(module)
    
    # Все уровни должны быть проверены
    assert len(result) >= 3
    
    print("✓ Тест цепочки await пройден")


def main():
    test_async_multiple_functions()
    test_async_with_mixed_functions()
    test_async_await_chain()
    print("\n✅ Все дополнительные тесты async прошли!")


if __name__ == "__main__":
    main()