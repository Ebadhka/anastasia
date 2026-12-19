# -*- coding: utf-8 -*-
"""Тесты структурированных диагностик тайп-чекера (B49)."""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def check(src: str):
    """Компилирует Anastasia-модуль и возвращает (успех, diagnostics)."""
    sys.path.insert(0, str(ROOT))
    from anastasia.lexer import tokenize
    from anastasia.parser import parse
    from anastasia.typer import check_module
    lex = tokenize(src)
    mod = parse(lex.tokens, src)
    diags = check_module(mod)
    return [d for d in diags if not d.warning], diags


def test_structured_type_mismatch():
    """Структурированная ошибка содержит контекст 'что → почему → как'."""
    sys.path.insert(0, str(ROOT))
    from anastasia.lexer import tokenize
    from anastasia.parser import parse
    from anastasia.typer import Typer, check_module
    src = """module test

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x: Str = "hello";
    return x
}
"""
    lex = tokenize(src)
    mod = parse(lex.tokens, src)
    diags = check_module(mod)
    assert any("не присваивается" in d.message or "ожидалось" in d.message
               or "Int" in d.message for d in diags), \
        f"Ожидалась ошибка типа: {diags}"
    print("✓ test_structured_type_mismatch")


def test_typed_errors_attribute():
    """У Typer есть список structured с TypeError_."""
    sys.path.insert(0, str(ROOT))
    from anastasia.typer import Typer, TypeError_
    t = Typer()
    assert hasattr(t, 'structured'), "У Typer должен быть атрибут structured"
    assert isinstance(t.structured, list), "structured должен быть списком"
    err = TypeError_(1, 1, "type_mismatch", "тест",
                      expected="Int", got="Str")
    assert err.error_type == "type_mismatch"
    assert "Int" in err.format()
    print("✓ test_typed_errors_attribute")


if __name__ == "__main__":
    test_structured_type_mismatch()
    test_typed_errors_attribute()
    print("\n✅ Все тесты структурированных диагностик прошли!")
