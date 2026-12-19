"""
CLI для CAIR.

Использование:
    python -m cair "find max in list of numbers"
    python -m cair "filter even numbers"
    python -m cair --mlir "sum of numbers"

Пайплайн:
    text -> SGG(граф) -> CV(верификация) -> CC(код)
"""
from __future__ import annotations

import argparse
import sys

from .sgg import generate
from .cv import verify
from .cc import compile_python, compile_mlir


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="cair",
        description="CAIR — Contract-Aware IR прототип.",
    )
    parser.add_argument("text", nargs="+",
                        help="описание функции на естественном языке")
    parser.add_argument("--mlir", action="store_true",
                        help="сгенерировать MLIR-текст вместо Python")
    parser.add_argument("--graph", action="store_true",
                        help="только показать граф")
    args = parser.parse_args()

    text = " ".join(args.text)

    # 1. SGG: текст -> граф
    graph = generate(text)
    if graph is None:
        print("не распознано:", text, file=sys.stderr)
        return 1

    # 2. CV: верификация
    errors = verify(graph)
    if errors:
        print("верификация не пройдена:", file=sys.stderr)
        for e in errors:
            print(f"  {e.line}: {e.message}", file=sys.stderr)
        return 2

    # 3. CC: код
    if args.graph:
        print(graph.render())
        return 0
    if args.mlir:
        print(compile_mlir(graph))
    else:
        print(compile_python(graph))
    return 0


if __name__ == "__main__":
    sys.exit(main())