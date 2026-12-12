"""CLI языка Axiom: запуск интерпретатора и (позже) трансляции в Rust.

Использование:
    python -m axiomc.cli run   <file.axiom> [--entry main]
    python -m axiomc.cli rust  <file.axiom> [-o out.rs]
    python -m axiomc.cli check <file.axiom>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .lexer import tokenize
from .parser import parse, ParseError
from .typer import check_module
from .vm import AxiomError, interpret


def read_source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def cmd_run(args: argparse.Namespace) -> int:
    src = read_source(Path(args.file))
    result = tokenize(src)
    if result.errors:
        for e in result.errors:
            print(f"lex error {e.line}:{e.col}: {e.message}", file=sys.stderr)
        return 1
    try:
        module = parse(result.tokens, src)
    except ParseError as e:
        print(f"parse error {e.line}:{e.col}: {e}", file=sys.stderr)
        return 1
    try:
        value = interpret(module, entry=args.entry)
    except AxiomError as e:
        print(f"runtime error: {e}", file=sys.stderr)
        return 1
    print(value)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    src = read_source(Path(args.file))
    result = tokenize(src)
    if result.errors:
        for e in result.errors:
            print(f"lex error {e.line}:{e.col}: {e.message}", file=sys.stderr)
        return 1
    try:
        module = parse(result.tokens, src)
    except ParseError as e:
        print(f"parse error {e.line}:{e.col}: {e}", file=sys.stderr)
        return 1
    diags = check_module(module)
    errors = [d for d in diags if not d.warning]
    warnings = [d for d in diags if d.warning]
    for d in warnings:
        print(f"warning {d.format()}", file=sys.stderr)
    if not errors:
        print("check ok" if not warnings else
              "check ok (with warnings)")
        return 0
    for d in errors:
        print(f"type error {d.format()}", file=sys.stderr)
    return 1


def cmd_rust(args: argparse.Namespace) -> int:
    src = read_source(Path(args.file))
    result = tokenize(src)
    if result.errors:
        for e in result.errors:
            print(f"lex error {e.line}:{e.col}: {e.message}", file=sys.stderr)
        return 1
    try:
        module = parse(result.tokens, src)
    except ParseError as e:
        print(f"parse error {e.line}:{e.col}: {e}", file=sys.stderr)
        return 1
    from .rust import transpile
    out = transpile(module, entry=args.entry)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="axiomc", description="Axiom Compiler")
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="интерпретировать и запустить")
    run.add_argument("file")
    run.add_argument("--entry", default="main")
    run.set_defaults(func=cmd_run)

    check = sub.add_parser("check", help="статическая проверка типов")
    check.add_argument("file")
    check.set_defaults(func=cmd_check)

    rust = sub.add_parser("rust", help="транслировать в Rust")
    rust.add_argument("file")
    rust.add_argument("--entry", default="main")
    rust.add_argument("-o", "--output", default=None,
                      help="записать в файл вместо stdout")
    rust.set_defaults(func=cmd_rust)

    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())