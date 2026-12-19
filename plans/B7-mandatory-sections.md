# B7: Обязательные секции `effects` / `requires` / `ensures`

## Разрыв
docs/02-syntax.md §5: сигнатура функции = типы + эффекты + контракты.
Секции `effects:`, `requires:`, `ensures:` **обязательны**; для отсутствия
ограничений канон — явные `requires: true` / `ensures: true`.
Парсер принимал функции без этих секций, а тайпер молча считал эффекты
чистыми и контракты пустыми.

## План (выполнено)
1. [x] `anastasia/typer.py`: проверка секций включена по умолчанию
   (`check_module(..., require_sections=True)`); диагностики:
   `функция '<name>': обязательна секция effects:`
   `функция '<name>': обязательна секция requires:`
   `функция '<name>': обязательна секция ensures:`.
2. [x] Режим `require_sections=False` — только для изолированных тестов
   других подсистем (тайпер-кейсы, система эффектов); CLI `check` всегда
   вызывает строгий режим по умолчанию.
3. [x] Примеры приведены к канону:
   - `examples/lexer.anastasia` — все 7 функций;
   - `examples/broken.anastasia`, `examples/broken_range.anastasia` — секции есть,
     намеренные ошибки типов сохранены;
   - `examples/indexing_str.anastasia` — секции есть, golden обновлён
     (`requires`/`ensures` теперь эмитятся как assert'ы).
4. [x] Тесты:
   - `tools/test_typer.py` — 5 строгих кейсов (все секции отсутствуют;
     отсутствует только одна из трёх; канон проходит), всего 60/60;
   - `tools/test_effect.py` — изолированный режим с пояснением в докстринге;
   - `tools/test_selfhost_lexer.py` и `tools/test_ranges.py` работают в
     строгом режиме на обновлённых примерах.
5. [x] `tools/run_tests.py` — ALL PASS (11 тестов).

## Проверка
- `python -X utf8 tools/run_tests.py` -> ALL PASS (11 тестов).
- `python -X utf8 tools/test_typer.py` -> 60/60.
- `python -X utf8 tools/test_effect.py` -> 10/10.
- `python -X utf8 tools/test_selfhost_lexer.py` -> 19/19.

## Примечания
- Ослабление только в API чекера для тестов; пользовательские входы
  (`anastasia check`) не могут его отключить.
- Секции уже участвовали в эмиссии Rust (`assert!`/`debug_assert!`),
  поэтому канонизация `indexing_str.anastasia` изменила golden-снимок.
- Обязательный `-> ReturnType` и `import` остаются отдельными разрывами;
  дженерики (B3) по-прежнему отложены.
