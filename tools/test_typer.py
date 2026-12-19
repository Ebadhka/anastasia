# -*- coding: utf-8 -*-
"""Тест-набор статического чекера (anastasia.typer).

Каждый кейс — исходник + ожидаемый список подстрок сообщений об ошибках
(пустой список = ошибок быть не должно). Сравнение строгое: число
ошибок должно совпадать, каждая ожидаемая подстрока — встречаться.

Покрывает исправленные дыры чекера:
  1. пустой вектор `[]` присваивается к `Vec<T>` (вывод типа элемента);
  2. гетерогенный векторный литерал `[1, "a"]` ловится;
  3. тип возврата функции `-> T` проверяется (включая голый `return`);
  4. смешение числа и строки в `+` запрещено (без неявного приведения);
  5. индекс-выражение контейнера Str/Vec обязан быть Int.
  6. `+` с Char: Char + Char отклоняется (двухсимвольная строка),
     Char + Str законны (Char — односимвольная строка).

Регрессионные кейсы (ранее и так ловились) — на месте, чтобы
исправление одной дыры не сломало другие.
"""
import sys
sys.path.insert(0, r"C:\Users\user\Desktop\OP")

from anastasia.lexer import tokenize
from anastasia.parser import parse, ParseError
from anastasia.typer import check_module


CASES = [
    # --- обязательные секции сигнатуры (docs/02 §5) -----------------------
    # Строгий режим (4-й элемент True); остальные кейсы проверяют другие
    # подсистемы и идут с require_sections=False.
    ("все секции сигнатуры отсутствуют — три ошибки",
     'module m\nfunc main() -> Int { return 0 }',
     ["функция 'main': обязательна секция effects:",
      "функция 'main': обязательна секция requires:",
      "функция 'main': обязательна секция ensures:"],
     True),
    ("отсутствует только effects",
     'module m\nfunc main() -> Int\n  requires: true\n  ensures: true\n'
     '{ return 0 }',
     ["функция 'main': обязательна секция effects:"],
     True),
    ("отсутствует только requires",
     'module m\nfunc main() -> Int\n  effects: Pure\n  ensures: true\n'
     '{ return 0 }',
     ["функция 'main': обязательна секция requires:"],
     True),
    ("отсутствует только ensures",
     'module m\nfunc main() -> Int\n  effects: Pure\n  requires: true\n'
     '{ return 0 }',
     ["функция 'main': обязательна секция ensures:"],
     True),
    ("канон: effects/requires/ensures на месте",
     'module m\nfunc main() -> Int\n  effects: Pure\n  requires: true\n'
     '  ensures: true\n{ return 0 }',
     [],
     True),
    # --- предикаты контрактов обязаны быть Bool (docs/04 §2.1–2.2) ---------
    ("requires обязан быть Bool",
     'module m\nfunc f(x: Int) -> Int\n  requires: x + 1\n  ensures: true\n'
     '{ return x }\nfunc main() -> Int { return 0 }',
     ["requires: ожидался Bool, получен Int"]),
    ("ensures обязан быть Bool",
     'module m\nfunc f(x: Int) -> Int\n  requires: true\n  ensures: x + 1\n'
     '{ return x }\nfunc main() -> Int { return 0 }',
     ["ensures: ожидался Bool, получен Int"]),
    # --- фикс 1: пустой вектор совместим с любым Vec<T> -------------------
    ("пустой вектор присваивается к Vec<Int>",
     'module m\nfunc main() -> Int { let v: Vec<Int> = []\nreturn 0 }',
     []),
    # --- фикс 2: гетерогенный литерал ловится ------------------------------
    ("векторный литерал со смешанными типами",
     'module m\nfunc main() -> Int { let v: Vec<Int> = [1, "a"]\nreturn 0 }',
     ["векторный литерал: элемент типа Str не согласуется с типом Int"]),
    ("однородный векторный литерал проходит",
     'module m\nfunc main() -> Int { let v: Vec<Int> = [1, 2, 3]\nreturn 0 }',
     []),
    # --- фикс 3: проверка типа возврата ------------------------------------
    ("возврат не того типа",
     'module m\nfunc bad() -> Int { return "x" }\nfunc main() -> Int { return 0 }',
     ["Str не соответствует Int"]),
    ("голый return в функции с -> T",
     'module m\nfunc bad() -> Int { return }',
     ["return без значения в функции, объявленной -> Int"]),
    ("отсутствует тип возврата — ошибка",
     'module m\nfunc run() { return }',
     ["функция 'run': обязателен тип возврата"]),
    ("явный -> Unit и голый return — законно",
     'module m\nfunc run() -> Unit { return }',
     []),
    # --- фикс 4: строгий + (число + строка — ошибка) -----------------------
    ("число + строка",
     'module m\nfunc main() -> Int { return 1 + "a" }',
     ["операнд '+' (правый): ожидалось число, получен Str"]),
    ("строка + число",
     'module m\nfunc main() -> Int { return "a" + 1 }',
     ["операнд '+' (левый): ожидалось число, получен Str"]),
    ("строка + строка — законно",
     'module m\nfunc main() -> Str { return "a" + "b" }',
     []),
    # --- конкатенация с Char (Char — односимвольная строка) -----------------
    ("Char + Char — ошибка (двухсимвольная строка)",
     'module m\nfunc main() -> Str\n{\n'
     '    let a: Char = chr(97)\n'
     '    let b: Char = chr(98)\n'
     '    return a + b\n'
     '}',
     ["Char + Char даёт двухсимвольную строку"]),
    ("Str + Char — законно",
     'module m\nfunc main() -> Str { return "a" + chr(97) }',
     []),
    ("Char + Str — законно",
     'module m\nfunc main() -> Str { return chr(97) + "a" }',
     []),
    ("Char + Int — ошибка",
     'module m\nfunc main() -> Int { return chr(97) + 1 }',
     ["операнд '+' (левый): ожидалось число, получен Char"]),
    ("Int + Char — ошибка",
     'module m\nfunc main() -> Int { return 1 + chr(97) }',
     ["операнд '+' (правый): ожидалось число, получен Char"]),
    # --- индекс контейнера обязан быть Int ---------------------------------
    ("индекс Str не-Int значением",
     'module m\nfunc main() -> Int\n  effects: Pure\n{\n'
     '    let s: Str = "ab"\n'
     '    let c: Char = s["x"]\n'
     '    return 0\n'
     '}',
     ["индекс: ожидался Int, получен Str"]),
    ("индекс Vec не-Int значением",
     'module m\nfunc main() -> Int\n  effects: Pure\n{\n'
     '    let v: Vec<Int> = [1, 2]\n'
     '    let z: Int = v["x"]\n'
     '    return 0\n'
     '}',
     ["индекс: ожидался Int, получен Str"]),
    ("индекс Str корректный индексом",
     'module m\nfunc main() -> Int\n  effects: Pure\n{\n'
     '    let s: Str = "ab"\n'
     '    let c: Char = s[0]\n'
     '    return 0\n'
     '}',
     []),
    # --- ранее работавшие проверки (регрессия) ------------------------------
    ("неизвестная функция",
     'module m\nfunc main() -> Int { return foo(1) }',
     ["вызов неизвестной функции 'foo'"]),
    ("неверное число аргументов",
     'module m\nfunc f(a: Int) -> Int { return a }\nfunc main() -> Int { return f(1, 2) }',
     ["функция 'f': неверное число аргументов"]),
    ("аргумент не того типа",
     'module m\nfunc f(a: Int) -> Int { return a }\nfunc main() -> Int { return f("x") }',
     ["аргумент 'a' функции 'f': Str не соответствует Int"]),
    ("неизвестное имя",
     'module m\nfunc main() -> Int { return zzz }',
     ["неизвестное имя 'zzz'"]),
    ("привязка не того типа",
     'module m\nfunc main() -> Int { var x: Int = 0\nx = "a"\nreturn x }',
     ["не присваивается к Int"]),
    ("привязка let не того типа",
     'module m\nfunc main() -> Int { let x: Int = "hello"\nreturn 0 }',
     ["привязка 'x': Str не присваивается к Int"]),
    ("условие if не-Bool",
     'module m\nfunc main() -> Int { if 1 { return 0 }\nreturn 1 }',
     ["условие if: ожидался Bool, получен Int"]),
    ("условие while не-Bool",
     'module m\nfunc main() -> Int { while "a" invariant true { return 0 }\nreturn 1 }',
     ["условие while: ожидался Bool, получен Str"]),
    # docs/02-syntax.md §9: while обязан иметь явный инвариант.
    ("while без инварианта — ошибка",
     'module m\nfunc main() -> Int { while false { return 0 }\nreturn 1 }',
     ["цикл while: требуется явный invariant"]),
    ("унарный минус не на числе",
     'module m\nfunc main() -> Str { return -"a" }',
     ["операнд унарного '-': ожидалось число, получен Str"]),
    # `!x` в этой минимальной системе типов возвращает тип операнда
    # (упрощение чекера), поэтому кейс берём как выражение-statement:
    # единственная ошибка — сам некорректный операнд.
    ("унарный не на Bool",
     'module m\nfunc main() -> Int\n  effects: Pure\n{\n'
     '    !"x"\n'
     '    return 0\n'
     '}',
     ["операнд унарного '!': ожидался Bool, получен Str"]),
    ("Bool в арифметике",
     'module m\nfunc main() -> Int { let b: Bool = true\nreturn b + 1 }',
     ["операнд '+' (левый): ожидалось число, получен Bool"]),
    ("сравнение разных типов",
     'module m\nfunc main() -> Bool { return 1 == "a" }',
     ["сравнение Int и Str"]),
    # --- позитивные кейсы (ложных срабатываний быть не должно) --------------
    ("чистая функция вызывает чистую",
     'module m\nfunc add(a: Int, b: Int) -> Int\n  effects: Pure\n{\n  return a + b\n}\n'
     'func main() -> Int\n  effects: Pure\n{\n  return add(1, 2)\n}',
     []),
    ("IO-функция вызывает чистую (норма)",
     'module m\nfunc pure_add(a: Int, b: Int) -> Int { return a + b }\n'
     'func main() -> Int\n  effects: IO { return pure_add(1, 2) }',
     []),
    # --- композиция эффектов (docs §5.2) ------------------------------------
    ("объявленная, но не вызванная IO-функция не мешает",
     'module m\nfunc read_input() -> Str\n  effects: IO\n{\n  return "x"\n}\n'
     'func main() -> Int\n  effects: Pure\n{\n  return 0\n}',
     []),  # read_input объявлена с IO, но нигде не вызывается
    ("чистая функция вызывает IO — ошибка",
     'module m\nfunc read_input() -> Str\n  effects: IO\n{\n  return "x"\n}\n'
     'func main() -> Int\n  effects: Pure\n{\n  let s: Str = read_input()\n'
     '  return 0\n}',
     ["функция 'read_input' имеет эффект(ы) io, но окружающая функция их не объявляет"]),
    ("IO внутри IO — композиция разрешена",
     'module m\nfunc inner() -> Int\n  effects: IO\n{\n  return 1\n}\n'
     'func outer() -> Int\n  effects: IO\n{\n  return inner()\n}\n'
     'func main() -> Int\n  effects: IO\n{\n  return outer()\n}',
     []),
    ("чистая внутри IO — разрешена",
     'module m\nfunc pure_add(a: Int, b: Int) -> Int { return a + b }\n'
     'func main() -> Int\n  effects: IO\n{\n  return pure_add(1, 2)\n}',
     []),
    ("IO внутри чистых функций, вызванных из IO — разрешена",
     'module m\nfunc a() -> Int\n  effects: IO\n{\n  return 1\n}\n'
     'func b() -> Int\n  effects: Pure\n{\n  return 2\n}\n'
     'func main() -> Int\n  effects: IO\n{\n  return a() + b()\n}',
     []),
    # --- инварианты доменных типов (docs/02-syntax.md §8, docs/04 §2.3) ----
    ("инвариант типа тип-чекается в окружении полей (type)",
     'module m\ntype Money invariant cents >= 0 { cents: Int }\n'
     'func main() -> Int { return 0 }',
     []),
    ("инвариант типа: синоним struct",
     'module m\nstruct Money invariant cents >= 0 { cents: Int }\n'
     'func main() -> Int { return 0 }',
     []),
    ("инвариант типа: неизвестное имя",
     'module m\nstruct Money invariant missing >= 0 { cents: Int }\n'
     'func main() -> Int { return 0 }',
     ["неизвестное имя 'missing'"]),
    ("инвариант типа: выражение не Bool",
     'module m\nstruct Money invariant cents + 1 { cents: Int }\n'
     'func main() -> Int { return 0 }',
     ["инвариант типа 'Money': ожидался Bool, получен Int"]),
    # --- мутабельность привязок (docs/02 §4, §10) --------------------------
    ("привязка let-привязке — ошибка",
     'module m\nfunc main() -> Int { let x: Int = 0\nx = 1\nreturn x }',
     ["присваивание неизменяемой привязке 'x' "
     "(изменяемая привязка объявляется через var)"]),
    ("привязка var-привязке — законно",
     'module m\nfunc main() -> Int { var x: Int = 0\nx = 1\nreturn x }',
     []),
    ("привязка параметру — законно",
     'module m\nfunc f(x: Int) -> Int { x = x + 1\nreturn x }\n'
     'func main() -> Int { return f(1) }',
     []),
    ("тень let в for не делает внешнюю var неизменяемой",
     'module m\nfunc main() -> Int { var x: Int = 0\n'
     'for i in 1..2 { let x: Int = 5 }\nx = 1\nreturn x }',
     []),
    # --- привязка полю записи (docs/04 §5, docs/02 §8) -----------------
    ("привязка поля var-привязки — законно",
     'module m\ntype Point { x: Int }\n'
     'func main() -> Int { var p: Point = Point { x: 1 }\n'
     'p.x = 2\nreturn p.x }',
     []),
    ("привязка поля параметра — законно",
     'module m\ntype Point { x: Int }\n'
     'func move(p: Point) -> Int { p.x = 1\nreturn p.x }\n'
     'func main() -> Int { return move(Point { x: 0 }) }',
     []),
    ("привязка поля let-привязки — ошибка",
     'module m\ntype Point { x: Int }\n'
     'func main() -> Int { let p: Point = Point { x: 1 }\n'
     'p.x = 2\nreturn p.x }',
     ["присваивание полю неизменяемой привязки 'p' "
     "(изменяемая привязка объявляется через var)"]),
    ("привязка поля не того типа",
     'module m\ntype Point { x: Int }\n'
     'func main() -> Int { var p: Point = Point { x: 1 }\n'
     'p.x = "a"\nreturn p.x }',
     ["привязка 'x': Str не присваивается к Int"]),
    ("тип поля известен при доступе",
     'module m\ntype Point { x: Int }\n'
     'func main() -> Int { let p: Point = Point { x: 1 }\n'
     'let s: Str = p.x\nreturn 0 }',
     ["привязка 's': Int не присваивается к Str"]),
    ("неизвестное поле типа",
     'module m\ntype Point { x: Int }\n'
     'func main() -> Int { let p: Point = Point { x: 1 }\n'
     'let y: Int = p.y\nreturn y }',
     ["у типа 'Point' нет поля 'y'"]),
    # --- old(...) в контрактах (docs/02 §7, docs/04 §2.2) ------------------
    ("old в ensures типизируется",
     'module m\nfunc f(x: Int) -> Int\n  effects: Pure\n'
     '  requires: true\n  ensures: result == old(x) + 1\n{\n'
     '    x = x + 1\n    return x\n}\n'
     'func main() -> Int { return f(1) }',
     []),
    ("old вне ensures — ошибка",
     'module m\nfunc f(x: Int) -> Int\n  effects: Pure\n'
     '  requires: old(x) > 0\n  ensures: true\n{\n    return x\n}\n'
     'func main() -> Int { return f(1) }',
     ["old(...) допустим только в ensures"]),
    ("old(result) — ошибка: до входа результата нет",
     'module m\nfunc f() -> Int\n  effects: Pure\n  requires: true\n'
     '  ensures: old(result) == 0\n{\n    return 1\n}\n'
     'func main() -> Int { return f() }',
     ["неизвестное имя 'result'"]),
    ("вложенный old — ошибка",
     'module m\nfunc f(x: Int) -> Int\n  effects: Pure\n  requires: true\n'
     '  ensures: old(old(x)) == 0\n{\n    return x\n}\n'
     'func main() -> Int { return f(1) }',
     ["old(...) не может быть вложенным"]),
]


def check(src: str, require_sections: bool = False):
    """Прогон источника через лексер/парсер/чекер; список сообщений.

    По умолчанию проверка секций сигнатуры отключена: большинство кейсов
    точечно проверяют другие правила и не обязаны быть каноническими
    программами. Кейсы про секции передают require_sections=True.
    """
    res = tokenize(src)
    if res.errors:
        raise AssertionError("лексер не ожидал ошибок: "
                             + "; ".join(e.message for e in res.errors))
    try:
        module = parse(res.tokens, src)
    except ParseError as e:
        raise AssertionError(f"парсер не ожидал ошибок: {e}") from e
    # Предупреждения (неиспользуемые привязки и т.п.) не считаются ошибками.
    return [d.message for d in
            check_module(module, require_sections=require_sections)
            if not d.warning]


def matches(actual: list, expected: list) -> bool:
    """Строгое сопоставление: ровно len(expected) сообщений, каждое
    ожидаемую подстроку содержит одно из оставшихся сообщений."""
    if len(actual) != len(expected):
        return False
    used = set()
    for exp in expected:
        for i, msg in enumerate(actual):
            if i not in used and exp in msg:
                used.add(i)
                break
        else:
            return False
    return True


def main() -> int:
    failures = 0
    for case in CASES:
        label, src, expected = case[0], case[1], case[2]
        strict = len(case) > 3 and case[3]
        try:
            actual = check(src, require_sections=strict)
        except AssertionError as e:
            print(f"[ FAIL ] {label}: {e}")
            failures += 1
            continue
        if matches(actual, expected):
            print(f"[ PASS ] {label}")
        else:
            print(f"[ FAIL ] {label}")
            print(f"    ожидали: {expected}")
            print(f"    получили: {actual}")
            failures += 1
    total = len(CASES)
    print(f"ИТОГ: {total - failures}/{total} прошло")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
