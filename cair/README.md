# CAIR — Contract-Aware IR Prototype

## Что это?

**CAIR** — это прототип системы, которая связывает:
1. **Генерацию кода из естественного языка** (через LLM или rule-based)
2. **Верификацию корректности** (типы, контракты)
3. **Компиляцию в производительный код** (Python, MLIR)

## Архитектура

```
Естественный язык / Шаблон
         ↓
    ┌─────────┐
    │   SGG   │  Semantic Graph Generator
    └────┬────┘  (текст → граф зависимостей)
         ↓
    ┌─────────┐
    │   CV    │  Contract Verifier
    └────┬────┘  (верификация типов и контрактов)
         ↓
    ┌─────────┐
    │   CC    │  Compiler
    └─────────┘  (граф → Python / MLIR)
```

## Компоненты

### 1. SGG (Semantic Graph Generator)
**Позиция:** `cair/sgg/`

Генерирует граф зависимостей из описания на естественном языке.

**MVP:** rule-based (без LLM), понимает:
- `find max in list of numbers` → `find_max`
- `sum of numbers` → `sum_numbers`
- `filter even numbers` → `filter_even`
- `double every number` → `double_numbers`
- `reverse a string` → `reverse_str`

**Расширение:** добавить новое правило в `RULES` + генератор графа.

### 2. CV (Contract Verifier)
**Позиция:** `cair/cv/`

Проверяет, что граф CAIR согласован:
- Все операции поддерживаются
- Нет неизвестных узлов
- Типы аргументов соответствуют типам параметров

**Будущее:** полная верификация через Z3/SMT.

### 3. CC (Compiler)
**Позиция:** `cair/cc/`

Компилирует граф в исполняемый код:
- `compile_python`: граф → Python-код
- `compile_mlir`: граф → MLIR-текст (задел)

## Использование

### CLI
```bash
# Сгенерировать Python-код
python -m cair "find max in list of numbers"

# Сгенерировать MLIR-текст
python -m cair --mlir "sum of numbers"

# Показать только граф
python -m cair --graph "filter even numbers"
```

### Программно
```python
from cair.sgg import generate
from cair.cv import verify
from cair.cc import compile_python

# 1. Генерация графа
graph = generate("find max in list of numbers")

# 2. Верификация
errors = verify(graph)
assert not errors, f"Верификация не пройдена: {errors}"

# 3. Компиляция
code = compile_python(graph)
print(code)
```

## Бенчмарки

Запуск всех тестов:
```bash
python -m cair.benchmarks
```

Что проверяется:
- Корректность генерации (распознавание описания)
- Корректность верификации (согласованность типов)
- Корректность исполнения (результат на реальных данных)

## Примеры

### Пример 1: find_max
```bash
$ python -m cair "find max in list of numbers"
def find_max(xs):
    result = xs[0]
    for x in xs:
        if x > result:
            result = x
    return result
```

### Пример 2: sum
```bash
$ python -m cair "sum of numbers"
def sum_numbers(xs):
    result = 0
    for x in xs:
        result += x
    return result
```

### Пример 3: filter_even
```bash
$ python -m cair "filter even numbers"
def filter_even(xs):
    return [x for x in xs if x % 2 == 0]
```

## Структура проекта

```
cair/
├── __init__.py          # Версия пакета
├── __main__.py          # Точка входа CLI
├── cli.py               # CLI-интерфейс
├── graph.py             # Схема графа (Node)
├── sgg/                 # Semantic Graph Generator
│   └── __init__.py      # Правила + генераторы графов
├── cv/                  # Contract Verifier
│   └── __init__.py      # Верификация типов
├── cc/                  # Compiler
│   └── __init__.py      # Компиляция в Python/MLIR
└── benchmarks/          # Бенчмарки
    ├── __init__.py      # Логика тестов
    └── __main__.py      # Точка входа
```

## 다음 단계 (Roadmap)

### Этап 1: Улучшение SGG
- [ ] Поддержка более сложных шаблонов
- [ ] Интеграция с LLM (GPT-4/Claude/Llama)
- [ ] Retrieval-Augmented Generation

### Этап 2: Полная верификация
- [ ] Интеграция с Z3
- [ ] Поддержка контрактов (pre/post conditions)
- [ ] Индуктивная верификация

### Этап 3: Компиляция
- [ ] Полная поддержка MLIR
- [ ] Оптимизации на уровне графа
- [ ] Валидация сгенерированного кода

### Этап 4: Экосистема
- [ ] Пакетный менеджер для CAIR-модулей
- [ ] Верификация зависимостей
- [ ] Инструменты для ревью

## Вывод

CAIR — это **не новый язык**, а **новый абстракционный уровень**:

```
Старый мир:  ИИ → текст → компилятор → код
Новый мир:   ИИ → граф → верификация → IR → код
```

**Ключевое преимущество:** верифицируемость на уровне генерации (до компиляции).

---

*Прототип создан: 15.12.2026*  
*Версия: 0.1.0*