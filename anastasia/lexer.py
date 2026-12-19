"""Лексер языка Anastasia.

Разбивает исходный текст на токены. Токены несут тип, текст и позицию
(line, col) для диагностики. Ключевые слова вынесены в таблицу.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


KEYWORDS = {
    "module": "module",
    "import": "import",
    "func": "func",
    "let": "let",
    "var": "var",
    "if": "if",
    "else": "else",
    "for": "for",
    "in": "in",
    "while": "while",
    "invariant": "invariant",
    "match": "match",
    "return": "return",
    "enum": "enum",
    "struct": "struct",
    "type": "type",
    "effects": "effects",
    "requires": "requires",
    "ensures": "ensures",
    "measure": "measure",
    "cost": "cost",
    "true": "true",
    "false": "false",
    "fn": "fn",
    "as": "as",
    "and": "and",
    "or": "or",
    "not": "not",
    "Unit": "Unit",
    "trait": "trait",
    "impl": "impl",
    "for": "for",
    "predicate": "predicate",
    "async": "async",
    "await": "await",
}

# Односимвольные и составные операторы (длиннее — раньше).
PUNCT = [
    ("==", "EQ"), ("!=", "NE"), ("<=", "LE"), (">=", "GE"),
    ("..", "DOTDOT"),
    ("->", "ARROW"), ("=>", "MATCH_ARROW"),
    ("(", "LPAREN"), (")", "RPAREN"),
    ("{", "LBRACE"), ("}", "RBRACE"),
    ("[", "LBRACKET"), ("]", "RBRACKET"),
    (",", "COMMA"), (":", "COLON"), (";", "SEMI"),
    ("=", "ASSIGN"),
    ("+", "PLUS"), ("-", "MINUS"), ("*", "STAR"), ("/", "SLASH"),
    ("%", "PERCENT"), ("<", "LT"), (">", "GT"), ("!", "NOT"),
    (".", "DOT"), ("&", "AMP"), ("|", "PIPE"),
]


@dataclass(frozen=True)
class Token:
    kind: str      # NAME, NUM, STR, KW, PUNCT, EOF, NEWLINE
    text: str
    line: int
    col: int

    def __repr__(self) -> str:  # удобно для отладки
        return f"Token({self.kind!r}, {self.text!r}, {self.line}:{self.col})"


@dataclass(frozen=True)
class LexError:
    message: str
    line: int
    col: int


class LexResult:
    def __init__(self) -> None:
        self.tokens: List[Token] = []
        self.errors: List[LexError] = []


def tokenize(source: str) -> LexResult:
    res = LexResult()
    src = source
    n = len(src)
    i = 0
    line = 1
    col = 1

    def err(msg: str) -> None:
        res.errors.append(LexError(msg, line, col))

    def peek() -> str:
        return src[i] if i < n else ""

    def advance() -> None:
        nonlocal i, line, col
        if src[i] == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1

    while i < n:
        c = src[i]

        # --- пробелы и комментарии ---
        if c == " " or c == "\t" or c == "\r":
            advance()
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                advance()
            continue

        # --- перевод строки как значимый токен: серии сворачиваются в один ---
        if c == "\n":
            nl_line, nl_col = line, col
            while i < n and src[i] == "\n":
                advance()
            res.tokens.append(Token("NEWLINE", "\n", nl_line, nl_col))
            continue

        start_line, start_col = line, col

        # --- строковая literal ---
        if c == '"':
            advance()
            buf = []
            closed = False
            while i < n:
                ch = src[i]
                if ch == '"':
                    advance()
                    closed = True
                    break
                if ch == "\\" and i + 1 < n:
                    advance()
                    esc = src[i]
                    buf.append({"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(esc, esc))
                    advance()
                    continue
                buf.append(ch)
                advance()
            if not closed:
                err("незакрытая строковая literal")
            res.tokens.append(Token("STR", "".join(buf), start_line, start_col))
            continue

        # --- число ---
        if c.isdigit():
            buf = []
            while i < n and (
                src[i].isdigit()
                or (src[i] == "." and src[i:i + 2] != "..")
            ):
                buf.append(src[i])
                advance()
            res.tokens.append(Token("NUM", "".join(buf), start_line, start_col))
            continue

        # --- идентификатор / ключевое слово ---
        if c.isalpha() or c == "_":
            buf = []
            while i < n and (src[i].isalnum() or src[i] == "_"):
                buf.append(src[i])
                advance()
            word = "".join(buf)
            if word in KEYWORDS:
                res.tokens.append(Token("KW", word, start_line, start_col))
            else:
                res.tokens.append(Token("NAME", word, start_line, start_col))
            continue

        # --- пунктуация / операторы ---
        matched = False
        for op, kind in PUNCT:
            if src.startswith(op, i):
                for _ in range(len(op)):
                    advance()
                res.tokens.append(Token("PUNCT", op, start_line, start_col))
                matched = True
                break
        if matched:
            continue

        err(f"неизвестный символ {c!r}")
        advance()

    res.tokens.append(Token("EOF", "", line, col))
    return res