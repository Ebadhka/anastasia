"""
Схема графа CAIR.

Узлы — типизированные объекты. Каждая нода имеет:
    - op: строка-операция (FUNC, PARAM, CONST, ADD, MOD, EQ, IF, FOR,
          PUSH, GET, CALL, RET, VEC...)
    - children: список дочерних узлов
    - attrs: произвольные атрибуты (type, value, cond...)

Верификатор и компилятор работают только с этими полями.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# Базовые типы данных, которые поддерживает IR.
BASE_TYPES = {
    "Int", "Float", "Str", "Bool", "Unit",
}


@dataclass
class Node:
    """Узел графа CAIR."""
    op: str
    children: list["Node"] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)

    # --- Удобные свойства ---------------------------------------------------
    @property
    def name(self) -> str:
        return self.attrs.get("name", "")

    def add(self, *children: "Node") -> "Node":
        self.children.extend(children)
        return self

    # --- Сериализация (JSON-граф) ------------------------------------------
    def to_dict(self) -> dict:
        d: dict[str, Any] = {"op": self.op}
        for k, v in self.attrs.items():
            # Не сериализуем узлы прямо в attrs — только scalar-ы.
            if not isinstance(v, Node):
                d[k] = v
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        return d

    @staticmethod
    def from_dict(d: dict) -> "Node":
        attrs = {k: v for k, v in d.items()
                 if k not in ("op", "children")}
        children = [Node.from_dict(c) for c in d.get("children", [])]
        return Node(op=d["op"], children=children, attrs=attrs)

    # --- Читаемое представление ---------------------------------------------
    def render(self, indent: int = 0) -> str:
        pad = "  " * indent
        attrs = {k: v for k, v in self.attrs.items()
                 if not isinstance(v, Node)}
        attrs_s = ""
        if attrs:
            attrs_s = " " + ", ".join(f"{k}={v!r}" for k, v in attrs.items())
        line = f"{pad}{self.op}{attrs_s}"
        if self.children:
            lines = [line]
            for c in self.children:
                lines.append(c.render(indent + 1))
            return "\n".join(lines)
        return line