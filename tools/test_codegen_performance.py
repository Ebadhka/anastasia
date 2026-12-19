"""Тесты производительности кодогенератора."""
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


def test_large_module_performance():
    """Производительность при большом количестве функций."""
    # Генерируем большой модуль с main функцией
    functions = []
    for i in range(99):
        functions.append(f'''
func func_{i}(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{{
    return x + {i}
}}
''')
    
    functions.append('''
func main() -> Unit
  effects: Pure
  requires: true
  ensures: true
{
    return
}
''')
    
    source = "module test\n\n" + "\n".join(functions)
    module = parse_source(source)
    
    start = time.time()
    rust_code = transpile(module)
    duration = time.time() - start
    
    # Должно быть быстро (менее 2 секунд)
    assert duration < 2.0, f"Кодогенерация слишком медленная: {duration} сек"
    # DCE удаляет неиспользуемые функции; main должен быть
    assert "fn main" in rust_code
    
    print(f"✓ Тест большой модуль пройден ({duration:.3f} сек)")


def test_nested_functions_performance():
    """Производительность при вложенных структурах."""
    source = '''
module test

struct Data {
  value: Int
}

func process(data: Data) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return data.value * 2
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let d = Data { value: 5 };
    return process(d)
}
'''
    start = time.time()
    module = parse_source(source)
    rust_code = transpile(module)
    duration = time.time() - start
    
    assert duration < 1.0, f"Кодогенерация слишком медленная: {duration} сек"
    print(f"✓ Тест вложенные структуры пройден ({duration:.3f} сек)")


def test_repeated_transpilation():
    """Повторная кодогенерация использует кэш."""
    source = '''
module test

func main() -> Unit
  effects: Pure
  requires: true
  ensures: true
{
    let x = calculate(5, 10);
    return
}

func calculate(x: Int, y: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x + y
}
'''
    module = parse_source(source)
    
    # Первая кодогенерация
    start1 = time.time()
    rust_code1 = transpile(module)
    duration1 = time.time() - start1
    
    # Вторая кодогенерация (должна использовать кэш)
    start2 = time.time()
    rust_code2 = transpile(module)
    duration2 = time.time() - start2
    
    # Обе должны быть былыми
    assert duration1 < 1.0, f"Первая кодогенерация медленная: {duration1:.3f}"
    assert duration2 < 1.0, f"Вторая кодогенерация медленная: {duration2:.3f}"
    
    print(f"✓ Тест повторная кодогенерация пройден (1: {duration1:.3f}, 2: {duration2:.3f})")


def main():
    test_large_module_performance()
    test_nested_functions_performance()
    test_repeated_transpilation()
    print("\n✅ Все тесты производительности прошли!")


if __name__ == "__main__":
    main()