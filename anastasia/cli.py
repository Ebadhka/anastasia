"""CLI языка Anastasia: запуск интерпретатора и (позже) трансляции в Rust.

Использование:
    python -m anastasia.cli run    <file.anastasia> [--entry main]
    python -m anastasia.cli rust   <file.anastasia> [-o out.rs]
    python -m anastasia.cli check  <file.anastasia> [--json]
    python -m anastasia.cli verify <file.anastasia> [--json]
    python -m anastasia.cli lsp    (stdio JSON-RPC для редакторов)
"""
from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

# На Windows stdout/stderr по умолчанию cp1251, а диагностики содержат
# UTF-8 символы (✓, кириллица) — принудительно переключаем на UTF-8,
# иначе print() падает с UnicodeEncodeError.
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
if hasattr(sys.stderr, "buffer"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

from .loader import ModuleError, load
from .typer import check_module
from .vm import AnastasiaError, interpret
from .diagnostics import from_module_error, from_typer, to_json


def load_module(path: str):
    """Прочитать модуль со всеми транзитивными импортами.

    Бросает `ModuleError`, если файл не найден, в lex/parse или
    разрешении импорта обнаружена ошибка.
    """
    return load(path)


def cmd_run(args: argparse.Namespace) -> int:
    try:
        module = load_module(args.file)
    except ModuleError as e:
        print(f"module error: {e}", file=sys.stderr)
        return 1
    try:
        value = interpret(module, entry=args.entry)
    except AnastasiaError as e:
        print(f"runtime error: {e}", file=sys.stderr)
        return 1
    print(value)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    try:
        module = load_module(args.file)
    except ModuleError as e:
        if args.json:
            print(to_json(from_module_error(e, args.file)))
        else:
            print(f"module error: {e}", file=sys.stderr)
        return 1
    diags = check_module(module)
    if args.json:
        print(to_json(from_typer(diags, args.file)))
        return 1 if any(not d.warning for d in diags) else 0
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


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        module = load_module(args.file)
    except ModuleError as e:
        if args.json:
            print(to_json(from_module_error(e, args.file)))
        else:
            print(f"module error: {e}", file=sys.stderr)
        return 1
    from .verifier import verify_module_detailed
    results = verify_module_detailed(module)
    if args.json:
        from .diagnostics import from_verifier
        # Извлекаем ProofResult для обратной совместимости
        proof_results = [r[1] for r in results]
        print(to_json(from_verifier(proof_results, args.file)))
        return 0 if all(r.proven for r in proof_results) else 1
    
    proven = 0
    for fn_name, proof, error in results:
        if proof.proven:
            print(f"proven  {fn_name}: {proof.obligation}")
            proven += 1
        else:
            # Используем структурированную ошибку если есть
            if error:
                print(error.format())
            else:
                print(f"unknown {fn_name}: {proof.obligation}")
    
    unknown = len(results) - proven
    print(f"verification: {len(results)} обязательств, "
          f"доказано {proven}, неизвестно {unknown}")
    return 0 if unknown == 0 else 1


def cmd_rust(args: argparse.Namespace) -> int:
    try:
        module = load_module(args.file)
    except ModuleError as e:
        print(f"module error: {e}", file=sys.stderr)
        return 1
    from .rust import transpile
    out = transpile(module, entry=args.entry)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    return 0


def cmd_lsp(args: argparse.Namespace) -> int:
    from .lsp import serve
    return serve()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="anastasia", description="Anastasia Compiler")
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="интерпретировать и запустить")
    run.add_argument("file")
    run.add_argument("--entry", default="main")
    run.set_defaults(func=cmd_run)

    check = sub.add_parser("check", help="статическая проверка типов")
    check.add_argument("file")
    check.add_argument("--json", action="store_true",
                       help="диагностики в JSON (для редакторов)")
    check.set_defaults(func=cmd_check)

    verify = sub.add_parser("verify",
                            help="доказать обязательства requires/ensures")
    verify.add_argument("file")
    verify.add_argument("--json", action="store_true",
                        help="диагностики в JSON (для редакторов)")
    verify.set_defaults(func=cmd_verify)

    rust = sub.add_parser("rust", help="транслировать в Rust")
    rust.add_argument("file")
    rust.add_argument("--entry", default="main")
    rust.add_argument("-o", "--output", default=None,
                      help="записать в файл вместо stdout")
    rust.set_defaults(func=cmd_rust)

    lsp = sub.add_parser("lsp",
                         help="LSP-сервер для редакторов (stdio)")
    lsp.set_defaults(func=cmd_lsp)

    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())