"""Тесты сообщений об ошибках для async-функций."""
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


def test_async_call_error_message():
    """Сообщение об ошибке содержит упоминание функции."""
    source = '''
module test

async func async_func() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 1
}

func sync_func() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x = async_func();
    return x
}
'''
    module = parse_source(source)
    errors = check_module(module)
    
    # Должна быть ошибка о async вызове
    async_errors = [e for e in errors if "async" in str(e).lower()]
    assert len(async_errors) > 0, "Должна быть ошибка о async вызове"
    
    # Проверяем что сообщение содержит упоминание функции
    error_str = str(async_errors[0])
    assert "async_func" in error_str, \
        f"Сообщение должно содержать имя функции, получено: {error_str}"
    
    print("✓ Тест сообщения об ошибке с упоминанием функции пройден")


def test_correct_async_usage():
    """Правильное использование async-функций не даёт ошибок."""
    source = '''
module test

async func async_func() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return 42
}

async func wrapper() -> Int
  effects: IO
  requires: true
  ensures: true
{
    return await async_func()
}
'''
    module = parse_source(source)
    errors = check_module(module)
    
    # Не должно быть ошибок
    async_errors = [e for e in errors if "async" in str(e).lower()]
    assert len(async_errors) == 0, f"Не должно быть ошибок при правильном использовании: {async_errors}"
    
    print("✓ Тест правильного использования async пройден")


def main():
    test_async_call_error_message()
    test_correct_async_usage()
    print("\n✅ Все тесты сообщений об ошибках прошли!")


if __name__ == "__main__":
    main()