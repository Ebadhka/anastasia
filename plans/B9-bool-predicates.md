# B9: Предикаты `requires` / `ensures` обязаны быть Bool

## Разрыв
docs/04-contracts.md §2.1–2.2: `requires:` и `ensures:` — предикаты, то
есть выражения типа Bool. Проверялись только типы внутри выражения; само
выражение могло быть `Int` (например, `requires: x + 1`). VM принимала
любую truthy-семантику, а Rust-бэкенд генерировал некомпилируемый
`assert!` с числом.

## План (выполнено)
1. [x] `anastasia/typer.py`: результат каждого `requires`/`ensures` проходит
   `_check_bool`; диагностики:
   `requires: ожидался Bool, получен <T>`
   `ensures: ожидался Bool, получен <T>`.
2. [x] Тесты (`tools/test_typer.py`): `requires: x + 1` и `ensures: x + 1`
   дают ровно по одной ошибке; всего 63/63.
3. [x] `tools/run_tests.py` — ALL PASS (11 тестов).

## Проверка
- `python -X utf8 tools/run_tests.py` -> ALL PASS.
- `python -X utf8 tools/test_typer.py` -> 63/63.
- `python -X utf8 tools/test_effect.py` -> 10/10.
- `python -X utf8 tools/test_selfhost_lexer.py` -> 19/19.

## Примечания
- Статическая проверка не зависит от `require_sections`: контракт-предикат
  обязан быть Bool всегда.
- VM по-прежнему использует truthiness для контрактов, если модуль запущен
  через CLI `run` в обход тайпера; это общее свойство `run`, а не отдельное
  послабление. Rust-бэкенд после этой проверки получает только Bool.
- `import` и дженерики (B3) остаются отдельными отложенными разрывами.
