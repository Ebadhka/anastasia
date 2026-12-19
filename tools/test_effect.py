# -*- coding: utf-8 -*-
"""Тест системы эффектов (anastasia.typer).

Проверяет композицию эффектов в изоляции от обязательности секций
сигнатуры (docs/02 §5): здесь `check_module(..., require_sections=False)`,
поэтому отсутствие `effects:`/`requires:`/`ensures:` не мешает кейсам.

Проверяет:
  • Pure-вызовы разрешены всегда (нейтральный элемент);
  • вызов функции с эффектом E внутри функции без E — ошибка;
  • вложенные не-чистые вызовы разрешены, если эффект объявлен;
  • отсутствие секции effects трактуется как Pure (для изолированной
    проверки эффектов; в строгом режиме это отдельная ошибка).

Каждый кейс — исходник; ожидаемое: либо None (ошибок быть не должно),
либо точный список сообщений.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anastasia.lexer import tokenize
from anastasia.parser import parse, ParseError
from anastasia.typer import check_module


CASES = [
    # (описание, исходник, ожидаемые сообщения или None)
    ("отсутствие секции effects трактуется как Pure (изолированно)",
     "module m\nfunc add(a: Int, b: Int) -> Int { return a + b }\n"
     "func main() -> Int { return add(1, 2) }\n",
     None),
    ("Pure внутри Pure — норма",
     "module m\nfunc add(a: Int, b: Int) -> Int\n  effects: Pure\n{\n  return a + b\n}\n"
     "func main() -> Int\n  effects: Pure\n{\n  return add(1, 2)\n}\n",
     None),
    ("чистая вызывает IO без объявления — ошибка",
     "module m\nfunc read_input() -> Str\n  effects: IO\n{\n  return \"x\"\n}\n"
     "func main() -> Int\n  effects: Pure\n{\n  return 0\n}\n"
     "func bad() -> Str\n  effects: Pure\n{\n  return read_input()\n}\n",
     ["функция 'read_input' имеет эффект(ы) io, но окружающая функция их не объявляет"]),
    ("неизвестный эффект — ошибка",
     "module m\nfunc f() -> Int\n  effects: Fire\n{\n  return 1\n}\n",
     ["неизвестный эффект 'Fire' в объявлении функции 'f'"]),
    ("дубликаты эффектов схлопываются — норма",
     "module m\nfunc f() -> Int\n  effects: Pure, Pure\n{\n  return 1\n}\n",
     None),
    ("несколько эффектов через запятую — норма",
     "module m\nfunc f() -> Int\n  effects: IO, State\n{\n  return 1\n}\n",
     None),
    ("IO внутри IO — норма",
     "module m\nfunc inner() -> Int\n  effects: IO\n{\n  return 1\n}\n"
     "func outer() -> Int\n  effects: IO\n{\n  return inner()\n}\n"
     "func main() -> Int\n  effects: IO\n{\n  return outer()\n}\n",
     None),
    ("чистая внутри IO — норма (pure нейтрален)",
     "module m\nfunc pure_add(a: Int, b: Int) -> Int { return a + b }\n"
     "func main() -> Int\n  effects: IO\n{\n  return pure_add(1, 2)\n}\n",
     None),
    ("необъявленные эффекты = чистота по умолчанию",
     "module m\nfunc f() -> Int { return 1 }\n"
     "func main() -> Int\n  effects: Pure\n{\n  return f()\n}\n",
     None),
    ("рекурсия внутри того же эффекта — норма",
     "module m\nfunc fact(n: Int) -> Int\n  effects: Pure\n{\n"
     "  if n <= 1 { return 1 }\n  return n * fact(n - 1)\n}\n",
     None),
]


def messages(src: str):
    res = tokenize(src)
    if res.errors:
        raise AssertionError("лексер не ожидал ошибок: "
                             + "; ".join(e.message for e in res.errors))
    try:
        module = parse(res.tokens, src)
    except ParseError as e:
        raise AssertionError(f"парсер не ожидал ошибок: {e}") from e
    return [d.message for d in
            check_module(module, require_sections=False)]


def main() -> int:
    failures = 0
    for name, src, expected in CASES:
        actual = messages(src)
        want = expected if expected is not None else []
        ok = actual == want
        status = "OK  " if ok else "FAIL"
        print(f"[{status}] {name}")
        if not ok:
            print(f"       ожидалось: {want!r}")
            print(f"       получено:  {actual!r}")
            failures += 1
    print(f"\nИТОГ: {len(CASES) - failures}/{len(CASES)} прошло")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())