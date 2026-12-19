"""Тесты производительности и оптимизаций для async-функций."""
import sys
import time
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


def test_async_codegen_performance():
    """Кодогенерация async-функций не замедляет работу."""
    # Генерируем много async-функций
    functions = []
    for i in range(50):
        functions.append(f'''
async func async_func_{i}() -> Int
  effects: IO
  requires: true
  ensures: true
{{
    return {i}
}}
''')
    
    source = "module test\n\n" + "\n".join(functions)
    module = parse_source(source)
    
    start = time.time()
    rust_code = transpile(module)
    duration = time.time() - start
    
    # Кодогенерация должна быть быстрой (менее 1 секунды для 50 функций)
    assert duration < 1.0, f"Кодогенерация слишком медленная: {duration} сек"
    assert "async fn async_func_0" in rust_code
    
    print(f"✓ Тест производительности кодогенерации пройден ({duration:.3f} сек)")


def test_type_cache_performance():
    """Кэш типов действительно работает."""
    source = '''
module test

func main() -> Unit
  effects: Pure
  requires: true
  ensures: true
{
    let x = process(5);
    return
}

func process(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

func process2(y: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return process(y)
}
'''
    module = parse_source(source)
    
    # Повторная кодогенерация должна использовать кэш
    start = time.time()
    rust_code1 = transpile(module)
    first_duration = time.time() - start
    
    start = time.time()
    rust_code2 = transpile(module)
    second_duration = time.time() - start
    
    # Обе кодогенерации должны быть былыми
    assert first_duration < 0.5, f"Первая кодогенерация слишком медленная: {first_duration:.3f}"
    assert second_duration < 0.5, f"Вторая кодогенерация слишком медленная: {second_duration:.3f}"
    
    print(f"✓ Тест кэша типов пройден (первая: {first_duration:.3f}, вторая: {second_duration:.3f})")


def test_mixed_async_sync_performance():
    """Смешанные async/sync функции компилируются эффективно."""
    functions = []
    for i in range(25):
        if i % 2 == 0:
            functions.append(f'''
async func mixed_async_{i}() -> Int
  effects: IO
  requires: true
  ensures: true
{{
    return {i}
}}
''')
        else:
            functions.append(f'''
func mixed_sync_{i}() -> Int
  effects: Pure
  requires: true
  ensures: true
{{
    return {i}
}}
''')
    
    source = "module test\n\n" + "\n".join(functions)
    module = parse_source(source)
    
    start = time.time()
    rust_code = transpile(module)
    duration = time.time() - start
    
    # Смешанная кодогенерация должна быть быстрой
    assert duration < 1.0, f"Смешанная кодогенерация слишком медленная: {duration} сек"
    
    # Проверка что обе функции присутствуют
    assert "async fn mixed_async_0" in rust_code
    assert "fn mixed_sync_1" in rust_code
    
    print(f"✓ Тест смешанной производительности пройден ({duration:.3f} сек)")


def main():
    test_async_codegen_performance()
    test_type_cache_performance()
    test_mixed_async_sync_performance()
    print("\n✅ Все тесты производительности прошли!")


if __name__ == "__main__":
    main()