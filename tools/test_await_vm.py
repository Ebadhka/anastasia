"""Тест обработки await выражений в VM."""
import sys
sys.path.insert(0, '.')

from anastasia.vm import interpret
from anastasia.parser import parse
from anastasia.lexer import tokenize


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_await_in_async_func():
    """Await внутри async функции корректно обрабатывается."""
    source = '''
module test

func compute() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 21
}

async func load() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = await compute();
    return x * 2
}
'''
    module = parse_source(source)
    result = interpret(module, "load")
    
    # await должен работать как pass-through
    assert result == 42
    
    print("✓ Тест await в async функции пройден")


def test_multiple_awaits():
    """Несколько await выражений в одной функции."""
    source = '''
module test

func val_a() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 1
}

func val_b() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 2
}

async func combine() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let a = await val_a();
    let b = await val_b();
    return a + b
}
'''
    module = parse_source(source)
    result = interpret(module, "combine")
    
    assert result == 3
    
    print("✓ Тест множественных await пройден")


def main():
    test_await_in_async_func()
    test_multiple_awaits()
    print("\n✅ Все тесты VM с await прошли!")


if __name__ == "__main__":
    main()