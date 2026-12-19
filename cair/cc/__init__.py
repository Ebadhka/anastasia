"""
CC — Compiler.

MVP:
    - compile_python: граф CAIR -> Python-код (для проверки на реальных данных)
    - compile_mlir:   граф CAIR -> MLIR-текст (задел на будущее)

Здесь мы «ниже» опираемся на реальные операции, а не на псевдокод.
"""
from __future__ import annotations

from ..graph import Node


# ---------------------------------------------------------------------------
# compile_python
# ---------------------------------------------------------------------------
def compile_python(graph: Node) -> str:
    """Компилирует граф в исполняемый Python-код."""
    lines: list[str] = []
    _emit_python(graph, lines, indent=0)
    return "\n".join(lines)


def _emit_python(n: Node, lines: list[str], indent: int) -> None:
    pad = "    " * indent
    op = n.op
    if op == "FUNC":
        name = n.attrs.get("name", "f")
        param = n.attrs.get("param", "x")
        lines.append(f"def {name}({param}):")
        # Если есть children — это тело функции.
        if n.children:
            for c in n.children:
                _emit_python(c, lines, indent + 1)
        else:
            lines.append(f"{pad}pass")
    elif op == "SEQ":
        for c in n.children:
            _emit_python(c, lines, indent)
    elif op == "INIT":
        var = n.attrs.get("var", "x")
        frm = n.attrs.get("from", "0")
        lines.append(f"{pad}{var} = {frm}")
    elif op == "FOR":
        var = n.attrs.get("var", "x")
        iter_ = n.attrs.get("iter", "xs")
        lines.append(f"{pad}for {var} in {iter_}:")
        for c in n.children:
            _emit_python(c, lines, indent + 1)
    elif op == "COND":
        cond = n.attrs.get("if", "x > result")
        lines.append(f"{pad}if {cond}:")
        for c in n.children:
            _emit_python(c, lines, indent + 1)
    elif op == "ASSIGN":
        var = n.attrs.get("var", "result")
        val = n.attrs.get("val", "x")
        lines.append(f"{pad}{var} = {val}")
    elif op == "RETURN":
        var = n.attrs.get("var", "result")
        lines.append(f"{pad}return {var}")
    elif op == "SUM":
        lines.append(f"{pad}result = 0")
        lines.append(f"{pad}for x in xs:")
        lines.append(f"{pad}    result += x")
        lines.append(f"{pad}return result")
    elif op == "FILTER":
        iter_ = n.attrs.get("iter", "xs")
        lines.append(f"{pad}return [x for x in {iter_} if x % 2 == 0]")
    elif op == "MAP":
        fn = n.attrs.get("fn", "x*2")
        iter_ = n.attrs.get("iter", "xs")
        lines.append(f"{pad}return [{fn} for x in {iter_}]")
    elif op == "REVERSE":
        iter_ = n.attrs.get("iter", "s")
        lines.append(f"{pad}return ''.join(reversed({iter_}))")


# ---------------------------------------------------------------------------
# compile_mlir (задел)
# ---------------------------------------------------------------------------
def compile_mlir(graph: Node) -> str:
    """Задел: граф CAIR -> MLIR-текст. Пока — заглушка."""
    return "; MLIR-компиляция пока не реализована\n" + \
           "; граф:\n" + "\n".join(graph.render().splitlines())


if __name__ == "__main__":
    import sys
    from ..sgg import generate
    text = " ".join(sys.argv[1:])
    g = generate(text)
    if g:
        print(compile_python(g))
    else:
        print("не распознано:", text)