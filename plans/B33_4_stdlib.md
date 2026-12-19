# План B33.4: Стандартная библиотека (базовые функции)

## Проблема
Сейчас язык имеет только базовые типы и операции. Для реальной работы нужны:
- Работать с `Vec<T>`: добавление, удаление, итерация
- Работать с `Option<T>`: unwrap, map, filter
- Работать с `Result<T, E>`: unwrap, map, combine
- Базовые математические функции

## Решение
Добавить стандартную библиотеку на уровне языка (не Rust backend).

### 1. Методы Vec<T>
```anastasia
// Добавление элемента
func push(self: Vec<T>, item: T) -> Vec<T>

// Длина
func len(self: Vec<T>) -> Int

// Доступ к элементу (с проверкой границ)
func get(self: Vec<T>, index: Int) -> Option<T>

// Итерация
func map<T, U>(self: Vec<T>, f: fn(T) -> U) -> Vec<U>
func filter<T>(self: Vec<T>, pred: fn(T) -> Bool) -> Vec<T>

// Сумма/произведение
func fold<T, U>(self: Vec<T>, init: U, f: fn(U, T) -> U) -> U
```

### 2. Методы Option<T>
```anastasia
// Извлечение значения
func unwrap<T>(self: Option<T>) -> T  // panic при None
func unwrap_or<T>(self: Option<T>, default: T) -> T
func unwrap_or_else<T, F>(self: Option<T>, f: F) -> T

// Преобразование
func map<T, U>(self: Option<T>, f: fn(T) -> U) -> Option<U>
func and_then<T, U>(self: Option<T>, f: fn(T) -> Option<U>) -> Option<U>

// Фильтрация
func filter<T>(self: Option<T>, pred: fn(T) -> Bool) -> Option<T>
```

### 3. Методы Result<T, E>
```anastasia
// Извлечение значения
func unwrap<T, E>(self: Result<T, E>) -> T  // panic при Err
func unwrap_or<T, E>(self: Result<T, E>, default: T) -> T
func unwrap_or_else<T, E, F>(self: Result<T, E>, f: fn(E) -> T) -> T

// Преобразование
func map<T, U, E>(self: Result<T, E>, f: fn(T) -> U) -> Result<U, E>
func map_err<T, E, F>(self: Result<T, E>, f: fn(E) -> F) -> Result<T, F>
func and_then<T, U, E>(self: Result<T, E>, f: fn(T) -> Result<U, E>) -> Result<U, E>

// Комбинирование
func zip<T, U, E>(self: Result<T, E>, other: Result<U, E>) -> Result<(T, U), E>
```

### 4. Базовые математические функции
```anastasia
// abs, min, max
func abs(x: Int) -> Int
func min(a: Int, b: Int) -> Int
func max(a: Int, b: Int) -> Int

// Степень
func pow(base: Int, exp: Int) -> Int

// Деление с остатком
func div_mod(a: Int, b: Int) -> (Int, Int)  // ( quotient, remainder )
```

## Реализация

### Этап 1: Методы для существующих типов
- Добавить методы в парсер/AST
- Реализовать в VM
- Добавить в Rust backend

### Этап 2: Функции высших порядков
- `map`, `filter`, `fold` для Vec
- Требуют замыканий (см. план B34)

### Этап 3: Интеграция с тайп-чекером
- Тайп-чекер должен знать о методах
- Вывод типов для generics

## Критерии успеха
1. Можно писать реальный код на языке
2. Все методы покрыты тестами
3. VM и Rust backend дают одинаковый результат

## Оценка времени
- Методы Vec: ~3-4 часа
- Методы Option/Result: ~2-3 часа  
- Математические функции: ~1 час
- Тестирование: ~2 часа
- **Итого:** ~8-10 часов (2 рабочих дня)