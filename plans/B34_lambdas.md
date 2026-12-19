# План B34: Замыкания / лямбды

## Цель
Добавить поддержку анонимных функций (лямбд) для функций высших порядков.

## Синтаксис

### Вариант 1: pipe-синтаксис (как в Rust)
```anastasia
let double = |x: Int| x * 2;
let result = double(5);  // 10
```

### Вариант 2: явный синтаксис fn
```anastasia
let double = fn(x: Int) -> Int { x * 2 };
```

### Вариант 3: блок с return
```anastasia
let double = fn(x: Int) -> Int {
    return x * 2;
};
```

## Реализация

### 1. AST (ast.py)
```python
@dataclass
class Lambda(Expr):
    """Анонимная функция (лямбда)."""
    params: List[tuple]  # [(имя, тип), ...]
    ret_ty: Optional[TypeRef]
    body: Expr
    captured: List[str] = field(default_factory=list)  # захваченные переменные
```

### 2. Парсер (parser.py)
- Добавить в `parse_primary` разбор `|params| expr` или `fn(params) -> RetTy { body }`
- Поддержать захват переменных из внешнего скоупа

### 3. VM (vm.py)
- Замыкания: при создании лямбды захватить текущее окружение
- Вызов лямбды: создать новое окружение с параметрами + захваченными

### 4. Типизация (typer.py)
- Вывод типов для параметров и возвращаемого типа
- Проверка совместимости при использовании

## План тестов

### Базовые тесты
1. Простая лямбда без захвата
2. Лямбда с одним параметром
3. Лямбда с несколькими параметрами
4. Лямбда с захватом переменной
5. Вложенные лямбды
6. Рекурсивная лямбда (через let rec)

### Тесты с функциями высших порядков
1. `map` — применяет функцию к каждому элементу
2. `filter` — фильтрует по предикату
3. `fold` — сворачивает список
4. Цепочки комбинаторов

### Тесты с Option/Result
1. `Option.map` — преобразование значения
2. `Option.and_then` — цепочка
3. `Result.map` — преобразование успеха
4. `Result.and_then` — цепочка

## Примеры использования

### map для Vec
```anastasia
func main() -> Vec<Int>
  effects: Pure
  requires: true
  ensures: true
{
    let nums: Vec<Int> = [1, 2, 3];
    let doubled = map(nums, |x: Int| x * 2);
    return doubled;  // [2, 4, 6]
}
```

### filter для Vec
```anastasia
func main() -> Vec<Int>
  effects: Pure
  requires: true
  ensures: true
{
    let nums: Vec<Int> = [1, 2, 3, 4, 5];
    let evens = filter(nums, |x: Int| x % 2 == 0);
    return evens;  // [2, 4]
}
```

### fold для Vec
```anastasia
func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let nums: Vec<Int> = [1, 2, 3, 4, 5];
    let sum = fold(nums, 0, |acc: Int, x: Int| acc + x);
    return sum;  // 15
}
```

## Приоритет реализации
1. **Высокий**: Базовые лямбды (синтаксис + VM)
2. **Средний**: Захват переменных
3. **Низкий**: Рекурсивные лямбды, оптимизации

## Оценка времени
- AST + парсер: ~2-3 часа
- VM (замыкания): ~2-3 часа
- Типизация: ~1-2 часа
- Тестирование: ~2 часа
- **Итого:** ~7-10 часов (1-1.5 рабочих дня)