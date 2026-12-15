"""Минимальный LSP-сервер Axiom (stdio, JSON-RPC 2.0) — B14.2.

Редакторская интеграция: диагностики с позициями для открытого документа.
Поддерживаются:

* `initialize` → capabilities (`textDocumentSync = 1`, полная синхронизация);
* `textDocument/didOpen`, `textDocument/didChange` →
  `textDocument/publishDiagnostics` (parse + тайп-чекер + верификатор);
* `shutdown` / `exit`.

Импорты в режиме редактора не разрешаются: диагностика строится только
по тексту открытого документа (загрузка через `loader` — отдельная
команда `axiomc check`).

Запуск: `python -m axiomc.cli lsp` (stdio).
"""
from __future__ import annotations

import json
import sys
from typing import Callable, List, Optional

from .diagnostics import Diag, from_typer, from_verifier
from .lexer import tokenize
from .parser import parse, ParseError
from .typer import check_module
from .verifier import verify_module


# ---------------------------------------------------------------------------
# Анализ текста документа
# ---------------------------------------------------------------------------

def analyze_text(text: str, file_label: str = "<editor>") -> List[Diag]:
    """Диагностики по тексту документа: parse -> типы -> обязательства."""
    lex = tokenize(text)
    if lex.errors:
        return [Diag(file_label, e.line, e.col, "error", "parse", e.message)
                for e in lex.errors]
    try:
        module = parse(lex.tokens, text)
    except ParseError as e:
        return [Diag(file_label, getattr(e, "line", 0) or 0,
                     getattr(e, "col", 0) or 0, "error", "parse", str(e))]
    diags = from_typer(check_module(module), file_label)
    # Обязательства проверяем только на тип-корректном модуле:
    # на битом дереве верификатор всё равно даст лишь шум/unknown.
    if not any(d.severity == "error" for d in diags):
        diags += from_verifier(verify_module(module), file_label)
    return diags


# ---------------------------------------------------------------------------
# LSP: преобразование диагностик
# ---------------------------------------------------------------------------

_SEVERITY = {"error": 1, "warning": 2, "info": 3, "hint": 4}


def to_lsp_diagnostics(diags) -> List[dict]:
    """Diag -> LSP Diagnostic (позиции 0-based, диапазон — один символ)."""
    out = []
    for d in diags:
        line = max(0, d.line - 1)
        col = max(0, d.col - 1)
        out.append({
            "range": {
                "start": {"line": line, "character": col},
                "end": {"line": line, "character": col + 1},
            },
            "severity": _SEVERITY.get(d.severity, 1),
            "source": d.source,
            "message": d.message,
        })
    return out


# ---------------------------------------------------------------------------
# JSON-RPC / stdio
# ---------------------------------------------------------------------------

Send = Callable[[dict], None]


def read_message(stream) -> Optional[dict]:
    """Прочитать одно сообщение с Content-Length-фреймингом (binary stream)."""
    headers = {}
    while True:
        raw = stream.readline()
        if not raw:
            return None
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            break
        key, _, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    length = int(headers.get("content-length", "0"))
    body = stream.read(length)
    if not body:
        return None
    return json.loads(body.decode("utf-8"))


def write_message(stream, obj: dict) -> None:
    """Записать одно сообщение с Content-Length-фреймингом (binary stream)."""
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    stream.write(b"Content-Length: %d\r\n\r\n" % len(data))
    stream.write(data)
    stream.flush()


_INITIALIZE_RESULT = {
    "capabilities": {
        "textDocumentSync": 1,  # полная синхронизация текста
        "completionProvider": {
            "resolveProvider": False,
            "triggerCharacters": ["."],
        },
    },
    "serverInfo": {"name": "axiomc-lsp", "version": "0.1"},
}


def _document_text(params: dict) -> tuple:
    """(uri, text) из params didOpen/didChange."""
    doc = params.get("textDocument", {})
    uri = doc.get("uri", "")
    text = doc.get("text")
    if text is None:
        changes = params.get("contentChanges") or []
        if changes:
            text = changes[-1].get("text", "")
    return uri, text or ""


def _collect_symbols(text: str):
    """Собрать все идентификаторы и ключевые слова из текста документа."""
    import re
    # Идентификаторы (после func, let, и т.д.)
    symbols = set()
    # Простые идентификаторы
    for m in re.finditer(r'\b([a-zA-Z_][a-zA-Z0-9_]*)\b', text):
        symbols.add(m.group(1))
    return symbols


def _make_completion_item(name: str, kind: int = 1):
    """Создать LSP CompletionItem."""
    return {
        "label": name,
        "kind": kind,  # 1=Function, 2=Variable, 3=Field, etc.
        "detail": "",
        "insertText": name,
    }


def _publish(uri: str, text: str, send: Send) -> None:
    file_label = uri.rsplit("/", 1)[-1] or uri
    diags = analyze_text(text, file_label)
    send({
        "jsonrpc": "2.0",
        "method": "textDocument/publishDiagnostics",
        "params": {"uri": uri, "diagnostics": to_lsp_diagnostics(diags)},
    })


def handle(message: dict, send: Send) -> bool:
    """Обработать одно сообщение; False — завершить сервер."""
    method = message.get("method")
    params = message.get("params") or {}
    msg_id = message.get("id")

    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg_id, "result": _INITIALIZE_RESULT})
        return True
    if method == "initialized":
        return True
    if method == "shutdown":
        send({"jsonrpc": "2.0", "id": msg_id, "result": None})
        return True
    if method == "exit":
        return False
    if method in ("textDocument/didOpen", "textDocument/didChange"):
        uri, text = _document_text(params)
        _publish(uri, text, send)
        return True
    if method == "textDocument/completion":
        # Автодополнение: возвращаем все идентификаторы документа
        uri, text = _document_text(params)
        items = []
        for sym in _collect_symbols(text):
            items.append(_make_completion_item(sym, kind=1))
        send({
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"isIncomplete": False, "items": items},
        })
        return True
    return True  # прочие уведомления/запросы игнорируем


def serve(stdin=None, stdout=None) -> int:
    """Цикл LSP-сервера на stdio (binary streams)."""
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer

    def send(obj: dict) -> None:
        write_message(stdout, obj)

    while True:
        try:
            message = read_message(stdin)
        except Exception as e:  # разсинхронизированный поток — выходим
            print(f"lsp: bad message framing: {e}", file=sys.stderr)
            return 1
        if message is None:
            return 0
        try:
            if not handle(message, send):
                return 0
        except Exception as e:  # один документ не роняет сервер
            print(f"lsp: internal error: {e}", file=sys.stderr)
