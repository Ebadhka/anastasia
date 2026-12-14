"""Диагностики для редакторов: единый формат с позициями (B14.1).

Один объект — одна диагностика:

    {"file": "...", "line": 12, "col": 5, "severity": "error",
     "source": "type", "message": "..."}

- `severity`: `error` | `warning`;
- `source`: `parse` | `module` | `type` | `verify`;
- `line`/`col` — 1-based (как текстовые диагностики чекера).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Iterable, List


@dataclass(frozen=True)
class Diag:
    """Одна диагностика с позицией (строка/столбец — 1-based)."""

    file: str
    line: int
    col: int
    severity: str   # "error" | "warning"
    source: str     # "parse" | "module" | "type" | "verify"
    message: str
    # Структурированный контекст (B49): пары «ключ: значение».
    detail: tuple = ()


def from_typer(diags, file: str) -> List[Diag]:
    """Диагностики тайп-чекера (`typer.Diagnostic`).

    Для ошибок с контекстом (B49: ожидаемый/полученный тип, функция,
    подсказка) к сообщению добавляется контекст отдельной строкой.
    """
    out = []
    for d in diags:
        message = d.message
        detail = getattr(d, "detail", ()) or ()
        if detail:
            parts = [f"{key}: {value}" for key, value in detail]
            message = f"{message} ({'; '.join(parts)})"
        out.append(Diag(file, d.line, d.col,
                        "warning" if d.warning else "error", "type",
                        message, detail))
    return out


def from_module_error(error, file: str) -> List[Diag]:
    """Ошибка загрузки/лексинга/парсинга (`loader.ModuleError`)."""
    message = error.args[0] if error.args else str(error)
    source = "parse" if message.startswith(("lex error", "parse error")) \
        else "module"
    return [Diag(file, getattr(error, "line", 0) or 0,
                 getattr(error, "col", 0) or 0, "error", source, message)]


def from_verifier(results, file: str) -> List[Diag]:
    """Непроверенные обязательства (`verifier.ProofResult`).

    `proven` не даёт диагностики; `unknown` — предупреждение: верификатор
    звукен, но не полон, поэтому это не опровержение программы.
    """
    out = []
    for r in results:
        if r.proven:
            continue
        line, col = r.span if r.span else (0, 0)
        out.append(Diag(file, line, col, "warning", "verify",
                        f"{r.fn_name}: {r.obligation}"))
    return out


def to_json(diags: Iterable[Diag]) -> str:
    """Список диагностик -> JSON-документ (для редакторов)."""
    return json.dumps([asdict(d) for d in diags],
                      ensure_ascii=False, indent=2)
