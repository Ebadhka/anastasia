# -*- coding: utf-8 -*-
"""Тест самодостаточного лексера examples/lexer.anastasia через VM.

Прогоняет Anastasia-функцию tokenize (из examples/lexer.anastasia) в VM и сравнивает
её вывод с эталоном anastasia.lexer.tokenize на тех же исходниках.
Представление токена у самодостаточного лексера: [kind, text, str(line),
str(col)] — все поля Str; эталон приводится к тому же виду.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anastasia.lexer import tokenize
from anastasia.parser import parse
from anastasia.typer import check_module
from anastasia.vm import VM
from anastasia.ast import Function

LEXER_PATH = ROOT / "examples" / "lexer.anastasia"


def build_vm() -> VM:
    """Загружает examples/lexer.anastasia и регистрирует его функции в VM."""
    src = LEXER_PATH.read_text(encoding="utf-8")
    res = tokenize(src)
    if res.errors:
        raise AssertionError(
            "самодостаточный лексер не парсится: "
            + "; ".join(e.message for e in res.errors))
    module = parse(res.tokens, src)
    diags = [d for d in check_module(module) if not d.warning]
    if diags:
        raise AssertionError(
            "самодостаточный лексер не проходит чекер: "
            + "; ".join(d.message for d in diags))
    vm = VM(check_contracts=False)
    for decl in module.decls:
        if isinstance(decl, Function):
            vm.functions[decl.name] = decl
    if "tokenize" not in vm.functions:
        raise AssertionError("в модуле нет функции tokenize")
    return vm


# (метка, исходник, допустимы ли ошибки эталона).
# Эталон (Python-лексер) фиксирует ошибку на неизвестном символе и пропускает
# его; самодостаточный лексер Anastasia такие символы молча пропускает — потоки
# токенов при этом совпадают.
FIXTURES = [
    ("пустой источник", "", False),
    ("одно имя", "foo", False),
    ("все ключевые слова",
     "module import func let var if else for in while invariant match "
     "return effects requires ensures true false as and or not Unit",
     False),
    ("числа и арифметика", "1 + 2 * 3 - 4 / 5 % 6", False),
    ("сравнения", "a == b\na != b\na <= b\na >= b\na < b\na > b", False),
    ("диапазон и стрелка", "1..10 -> Int", False),
    ("вся пунктуация", "( ) [ ] { } , : ; . & | ! = + - * / % < >", False),
    ("простая строка", '"hello"', False),
    ("строка с escape-последовательностями",
     '"a\\tb\\nc\\"d\\\\e"', False),
    ("неизвестный escape остаётся символом", '"raw\\q"', False),
    ("escape carriage return", '"a\\rb"', False),
    ("символ CR как пробел", "x\r\ny", False),
    ("табуляция и CR в пробелах", " \t\r \n ", False),
    ("комментарий до конца строки", "// comment\nnext", False),
    ("код плюс хвостовой комментарий", "x = 1 // trailing\ny = 2", False),
    ("серии переводов строк сворачиваются", "let x = 1\n\n\n\nlet y = 2",
     False),
    ("числа с точками", "42 3.14 0.5 1.2.3 1..2", False),
    ("смешанный код",
     'func f(x: Int) -> Int { return x * 2 }  // удвоение\nlet y = f(21) y >= 42',
     False),
    ("неизвестный символ: эталон ошибается, самодостаточный пропускает",
     "a@b", True),
]


def main() -> int:
    vm = build_vm()
    failures = 0
    for label, src, allow_ref_errors in FIXTURES:
        ref = tokenize(src)
        ref_rows = [[t.kind, t.text, str(t.line), str(t.col)]
                    for t in ref.tokens]
        vm_rows = vm.call_function(vm.functions["tokenize"], [src])

        problems = []
        if vm_rows != ref_rows:
            problems.append("потоки токенов не совпадают")
        if ref.errors and not allow_ref_errors:
            problems.append("эталон дал ошибки лексера: "
                            + "; ".join(e.message for e in ref.errors))

        if problems:
            print(f"[ FAIL ] {label}")
            for p in problems:
                print(f"    {p}")
            if vm_rows != ref_rows:
                print(f"    vm : {vm_rows}")
                print(f"    эталон: {ref_rows}")
            failures += 1
        else:
            print(f"[ PASS ] {label}")

    total = len(FIXTURES)
    print(f"ИТОГ: {total - failures}/{total} прошло")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())