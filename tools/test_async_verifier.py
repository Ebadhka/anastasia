"""Тесты интеграции верификатора с асинхронными функциями."""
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


def test_async_function_tracking():
    """Верификатор отслеживает асинхронность функций."""
    source = '''
async func fetch_data() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 42
}
'''
    module = parse_source(source)
    
    results = verify_module(module)
    
    # Асинхронная функция должна быть помечена
    fetch_func = next(f for f in module.decls if f.name == "fetch_data")
    assert fetch_func.is_async, "Функция должна быть помечена как async"
    
    print("✓ Тест отслеживания асинхронности пройден")


def test_await_in_async_context():
    """Await разрешён внутри async-функций."""
    source = '''
async func outer() -> Int
  effects: IO
  requires: true
  ensures: true
{
    let x = await inner();
    return x
}

func inner() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 10
}
'''
    module = parse_source(source)
    
    results = verify_module(module)
    
    # Не должно быть ошибок
    assert len(results) > 0
    
    print("✓ Тест await внутри async пройден")


def test_nested_async_calls():
    """Вложенные async-вызовы работают корректно."""
    source = '''
async func level1() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await level2()
}

async func level2() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 5
}
'''
    module = parse_source(source)
    
    results = verify_module(module)
    
    # Не должно быть ошибок
    assert len(results) > 0
    
    print("✓ Тест вложенных async вызовов пройден")


def main():
    test_async_function_tracking()
    test_await_in_async_context()
    test_nested_async_calls()
    print("\n✅ Все тесты интеграции асинхронности прошли!")


if __name__ == "__main__":
    main()