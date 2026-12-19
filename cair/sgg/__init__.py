"""
SGG — Semantic Graph Generator.

MVP: rule-based. Понимает ограниченный набор естественных описаний
(на английском/русском) и строит граф CAIR.

Поддерживаемые шаблоны (MVP):
    "find max in list of numbers"        -> find_max
    "sum of numbers"                     -> sum
    "filter even numbers"                -> filter_even
    "double every number"                -> double
    "reverse a string"                   -> reverse_str

Розширение: добавить правило + опциональный LLM-фолбэк.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..graph import Node


# ---------------------------------------------------------------------------
# Правила: каждый — паттерн + генератор графа.
# ---------------------------------------------------------------------------
@dataclass
class Rule:
    pattern: re.Pattern
    kind: str            # тип задачи
    name: str            # имя функции
    param: str           # имя параметра
    param_type: str      # тип параметра (Vec<Int>, Str, ...)
    ret_type: str        # тип возврата


RULES: list[Rule] = [
    Rule(re.compile(r"\bfind\s+(?:the\s+)?max(?:imum)?\b", re.I),
         "find_max", "find_max", "xs", "Vec<Int>", "Int"),
    Rule(re.compile(r"\bsum\s+of\s+(?:the\s+)?numbers\b", re.I),
         "sum", "sum_numbers", "xs", "Vec<Int>", "Int"),
    Rule(re.compile(r"\bfilter\s+even\b", re.I),
         "filter_even", "filter_even", "xs", "Vec<Int>", "Vec<Int>"),
    Rule(re.compile(r"\bdouble\s+(?:every\s+)?number\b", re.I),
         "double", "double_numbers", "xs", "Vec<Int>", "Vec<Int>"),
    Rule(re.compile(r"\breverse\s+(?:a\s+)?string\b", re.I),
         "reverse_str", "reverse_str", "s", "Str", "Str"),
]


# ---------------------------------------------------------------------------
# Построение графа для каждого типа задачи.
# ---------------------------------------------------------------------------
def build_find_max(xs: Node) -> Node:
    """find_max(xs): Int — линейный поиск максимума."""
    return Node("FUNC",
                attrs={"name": "find_max", "param": "xs",
                       "ret_type": "Int"},
                children=[
                    Node("INIT", attrs={"var": "result", "from": "xs[0]"}),
                    Node("FOR", attrs={"var": "x", "iter": "xs"},
                         children=[
                             Node("COND", attrs={"if": "x > result"},
                                  children=[
                                      Node("ASSIGN",
                                           attrs={"var": "result", "val": "x"})
                                  ])
                         ]),
                    Node("RETURN", attrs={"var": "result"})
                ])


def build_sum(xs: Node) -> Node:
    """sum_numbers(xs): Int — сумма элементов."""
    return Node("FUNC",
                attrs={"name": "sum_numbers", "param": "xs",
                       "ret_type": "Int"},
                children=[Node("SUM", attrs={"iter": "xs"})])


def build_filter_even(xs: Node) -> Node:
    """filter_even(xs): Vec<Int> — оставить только чётные."""
    return Node("FUNC",
                attrs={"name": "filter_even", "param": "xs",
                       "ret_type": "Vec<Int>"},
                children=[Node("FILTER",
                               attrs={"cond": "even", "iter": "xs"})])


def build_double(xs: Node) -> Node:
    """double_numbers(xs): Vec<Int> — удвоить каждый элемент."""
    return Node("FUNC",
                attrs={"name": "double_numbers", "param": "xs",
                       "ret_type": "Vec<Int>"},
                children=[Node("MAP",
                               attrs={"fn": "x*2", "iter": "xs"})])


def build_reverse(s: Node) -> Node:
    """reverse_str(s): Str — развернуть строку."""
    return Node("FUNC",
                attrs={"name": "reverse_str", "param": "s",
                       "ret_type": "Str"},
                children=[Node("REVERSE", attrs={"iter": "s"})])


_BUILDERS = {
    "find_max": build_find_max,
    "sum": build_sum,
    "filter_even": build_filter_even,
    "double": build_double,
    "reverse_str": build_reverse,
}


# ---------------------------------------------------------------------------
# Точка входа SGG.
# ---------------------------------------------------------------------------
def generate(text: str) -> Node | None:
    """Пытается построить граф из описания на естественном языке."""
    for rule in RULES:
        if rule.pattern.search(text):
            builder = _BUILDERS[rule.kind]
            param_node = Node("PARAM",
                              attrs={"name": rule.param,
                                     "type": rule.param_type})
            return builder(param_node)
    return None


if __name__ == "__main__":
    import sys
    text = " ".join(sys.argv[1:])
    g = generate(text)
    if g:
        print(g.render())
    else:
        print("не распознано:", text)