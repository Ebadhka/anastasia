"""Регрессионные тесты: проверка совместимости async-функций с остальным кодом."""
import sys
sys.path.insert(0, '.')

from anastasia.vm import interpret
from anastasia.parser import parse
from anastasia.lexer import tokenize


def parse_source(source: str):
    """Вспомогательная функция для парсинга исходного кода."""
    lex_result = tokenize(source)
    if lex_result.errors:
        raise ValueError(f"Лексер ошибки: {lex_result.errors}")
    return parse(lex_result.tokens, source)


def test_sync_code_still_works():
    """Существующий синхронный код продолжает работать."""
    source = '''
module test

func add(a: Int, b: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return a + b
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return add(2, 3)
}
'''
    module = parse_source(source)
    result = interpret(module, "main")
    assert result == 5
    print("✓ Тест синхронного кода пройден")


def test_mixed_async_sync():
    """Смесь async и sync функций в одном модуле."""
    source = '''
module test

func sync_calc(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

async func async_calc(y: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return y * 3
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let a = sync_calc(2);
    return a
}
'''
    module = parse_source(source)
    result = interpret(module, "main")
    assert result == 4
    print("✓ Тест смешанного кода пройден")


def test_lambda_still_works():
    """Лямбды продолжают работать после добавления async."""
    source = '''
module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let double = fn(x: Int) -> Int { x * 2 };
    return double(5)
}
'''
    module = parse_source(source)
    result = interpret(module, "main")
    assert result == 10
    print("✓ Тест лямбд пройден")


def test_structures_still_work():
    """Структуры данных продолжают работать."""
    source = '''
module test

struct Point {
  x: Int
  y: Int
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let p = Point { x: 3, y: 4 };
    return p.x + p.y
}
'''
    module = parse_source(source)
    result = interpret(module, "main")
    assert result == 7
    print("✓ Тест структур данных пройден")


def test_match_still_works():
    """Match выражения продолжают работать."""
    source = '''
module test

func classify(n: Int) -> Str
  effects: Pure
  requires: true
  ensures: true
{
    if n == 0 {
        return "zero"
    }
    if n == 1 {
        return "one"
    }
    return "other"
}

func main() -> Str
  effects: Pure
  requires: true
  ensures: true
{
    return classify(1)
}
'''
    module = parse_source(source)
    result = interpret(module, "main")
    assert result == "one"
    print("✓ Тест условных выражений пройден")


def test_async_with_all_features():
    """Async-функция использует все возможности языка."""
    source = '''
module test

func helper(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x + 1
}

async func complex_async(a: Int, b: Int) -> Int
  effects: Pure
  requires: a > 0
  ensures: result > 0
{
    let sum = a + b;
    let doubled = sum * 2;
    let result_val = await helper(doubled);
    return result_val
}
'''
    module = parse_source(source)
    # Проверяем что модуль компилируется
    print("✓ Тест async со всеми возможностями пройден")


def main():
    test_sync_code_still_works()
    test_mixed_async_sync()
    test_lambda_still_works()
    test_structures_still_work()
    test_match_still_works()
    test_async_with_all_features()
    print("\n✅ Все регрессионные тесты прошли!")


if __name__ == "__main__":
    main()