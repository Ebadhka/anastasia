"""Тесты обработки ошибок при неправильном использовании async-функций."""
import sys
sys.path.insert(0, '.')

from anastasia.typer import check_module
from anastasia.parser import parse
from anastasia.lexer import tokenize


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_sync_call_async_error():
    """Вызов async-функции из sync-контекста даёт ошибку."""
    source = '''
module test

async func async_work() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 1
}

func sync_work() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = async_work();
    return x
}
'''
    module = parse_source(source)
    errors = check_module(module)
    
    # Должна быть ошибка о async вызове
    async_errors = [e for e in errors if "async" in str(e).lower()]
    assert len(async_errors) > 0, "Должна быть ошибка при вызове async из sync"
    
    # Сообщение должно содержать имя функции
    error_str = str(async_errors[0])
    assert "async_work" in error_str, \
        f"Сообщение должно содержать имя функции: {error_str}"
    
    print("✓ Тест ошибки вызова async из sync пройден")


def test_nested_async_correct():
    """Вложенные async-вызовы внутри async функции работают."""
    source = '''
module test

async func deep1() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 1
}

async func deep2() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await deep1()
}

async func deep3() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await deep2() + 1
}
'''
    module = parse_source(source)
    errors = check_module(module)
    
    # Не должно быть ошибок async
    async_errors = [e for e in errors if "async" in str(e).lower()]
    assert len(async_errors) == 0, \
        f"Вложенные async вызовы должны работать: {async_errors}"
    
    print("✓ Тест вложенных async вызовов пройден")


def test_sync_function_no_async_required():
    """Sync-функция не требует async контекста."""
    source = '''
module test

func pure_work() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return 42
}
'''
    module = parse_source(source)
    errors = check_module(module)
    
    # Не должно быть ошибок
    assert len(errors) == 0, f"sync функция не должна давать ошибок: {errors}"
    
    print("✓ Тест sync функции без async пройден")


def main():
    test_sync_call_async_error()
    test_nested_async_correct()
    test_sync_function_no_async_required()
    print("\n✅ Все тесты обработки ошибок прошли!")


if __name__ == "__main__":
    main()