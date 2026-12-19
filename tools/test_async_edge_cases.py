"""Тесты граничных условий для async-функций."""
import sys
sys.path.insert(0, '.')

from anastasia.rust import transpile
from anastasia.parser import parse
from anastasia.lexer import tokenize
from anastasia.vm import interpret


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер ошибки: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_async_empty_function():
    """Пустая async-функция (без тела)."""
    source = '''
module test

async func empty() -> Int
  effects: Pure
  requires: true
  ensures: true
{
}
'''
    # Должна компилироваться без ошибок
    module = parse_source(source)
    print("✓ Тест пустой async функции пройден")


def test_async_single_expression():
    """Async-функция с одним выражением."""
    source = '''
module test

async func single() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 1
}
'''
    module = parse_source(source)
    result = interpret(module, "single")
    assert result == 1
    print("✓ Тест async с одним выражением пройден")


def test_async_nested_awaits():
    """Вложенные await-выражения."""
    source = '''
module test

func base() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 5
}

async func middle() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = await base();
    return x * 2
}

async func top() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let y = await middle();
    return y + 1
}
'''
    module = parse_source(source)
    result = interpret(module, "top")
    assert result == 11  # 5 * 2 + 1
    print("✓ Тест вложенных await пройден")


def test_async_conditional_await():
    """Условные await-выражения."""
    source = '''
module test

func get_value(flag: Bool) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    if flag {
        return 10
    } else {
        return 20
    }
}

async func conditional() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = await get_value(true);
    return x
}
'''
    module = parse_source(source)
    result = interpret(module, "conditional")
    assert result == 10
    print("✓ Тест условных await пройден")


def test_async_multiple_returns():
    """Несколько точек выхода из async-функции."""
    source = '''
module test

func multi_return(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    if x > 0 {
        return x
    }
    return -x
}

async func wrapper() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return await multi_return(5)
}
'''
    module = parse_source(source)
    result = interpret(module, "wrapper")
    assert result == 5
    print("✓ Тест множественных выходов пройден")


def main():
    test_async_empty_function()
    test_async_single_expression()
    test_async_nested_awaits()
    test_async_conditional_await()
    test_async_multiple_returns()
    print("\n✅ Все тесты граничных условий прошли!")


if __name__ == "__main__":
    main()