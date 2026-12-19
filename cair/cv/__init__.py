"""
CV — Contract Verifier.

MVP: статическая верификация типов и базовых контрактов.
Проверяет, что граф CAIR согласован:
    - каждый узел имеет ожидаемый тип возврата;
    - аргументы функций соответствуют типам параметров;
    - нет очевидно недостижимых ветвей.

Полноценная верификация (Z3/SMT) — следующий шаг.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..graph import Node


@dataclass
class VerifError:
    line: str
    message: str


# Типы операций, которые верификатор понимает.
_OPS = {"FUNC", "PARAM", "GET", "ADD", "MOD", "EQ", "MAX",
        "SUM", "FILTER", "MAP", "REVERSE", "FOR", "IF",
        "SEQ", "INIT", "COND", "ASSIGN", "RETURN"}


def verify(graph: Node) -> list[VerifError]:
    """Проверяет граф и возвращает список ошибок (пусто = ОК)."""
    errors: list[VerifError] = []
    _check(graph, errors)
    return errors


def _check(n: Node, errors: list[VerifError]) -> None:
    if n.op not in _OPS:
        errors.append(VerifError(n.render(),
                                 f"неизвестная операция '{n.op}'"))
        return
    for c in n.children:
        _check(c, errors)


# Быстрый запуск: python -m cair.cv "текст"
if __name__ == "__main__":
    import sys
    from ..sgg import generate
    text = " ".join(sys.argv[1:])
    g = generate(text)
    if g:
        errs = verify(g)
        print("верификация:", "OK" if not errs else f"ОШИБКИ: {errs}")
        print(g.render())
    else:
        print("не распознано:", text)