"""Тесты LSP-сервера (anastasia/lsp.py, B14.2).

Юнит: анализ текста, преобразование диагностик, обработчики сообщений.
Интеграция: реальный процесс `python -m anastasia.cli lsp` — initialize,
didOpen (ошибка типа) -> publishDiagnostics, shutdown/exit.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from anastasia.lsp import (
    analyze_text, handle, to_lsp_diagnostics, read_message, write_message,
)
from anastasia.diagnostics import Diag

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BROKEN_SRC = """module t

func f() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    let x: Int = "hello"
    return x
}
"""

CLEAN_SRC = """module t

func f(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    return n
}
"""


def test_analyze_text():
    broken = analyze_text(BROKEN_SRC, "f.anastasia")
    assert broken and all(d.source == "type" for d in broken), broken
    assert any(d.line > 0 and d.col > 0 for d in broken), broken
    clean = analyze_text(CLEAN_SRC, "f.anastasia")
    assert clean == [], clean
    parse_err = analyze_text("module t\nfunc f( ->\n{\n", "f.anastasia")
    assert parse_err and parse_err[0].source == "parse", parse_err
    print("lsp: analyze_text ok")


def test_to_lsp_diagnostics():
    out = to_lsp_diagnostics([Diag("f.anastasia", 3, 5, "error", "type", "msg"),
                              Diag("f.anastasia", 1, 1, "warning", "verify", "w")])
    assert out[0]["range"]["start"] == {"line": 2, "character": 4}, out[0]
    assert out[0]["range"]["end"] == {"line": 2, "character": 5}, out[0]
    assert out[0]["severity"] == 1 and out[0]["source"] == "type", out[0]
    assert out[1]["severity"] == 2, out[1]
    print("lsp: to_lsp_diagnostics ok")


def test_handle():
    sent = []
    ok = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {}}, sent.append)
    assert ok and sent[0]["id"] == 1, sent
    assert sent[0]["result"]["capabilities"]["textDocumentSync"] == 1, sent
    assert handle({"jsonrpc": "2.0", "method": "initialized",
                   "params": {}}, sent.append) is True
    sent.clear()
    handle({"jsonrpc": "2.0", "method": "textDocument/didOpen",
            "params": {"textDocument": {"uri": "file:///t.anastasia",
                                        "text": BROKEN_SRC}}}, sent.append)
    assert len(sent) == 1 and sent[0]["method"] == \
        "textDocument/publishDiagnostics", sent
    assert sent[0]["params"]["uri"] == "file:///t.anastasia"
    assert sent[0]["params"]["diagnostics"], sent
    sent.clear()
    handle({"jsonrpc": "2.0", "method": "textDocument/didChange",
            "params": {"textDocument": {"uri": "file:///t.anastasia"},
                       "contentChanges": [{"text": CLEAN_SRC}]}}, sent.append)
    assert sent[0]["params"]["diagnostics"] == [], sent
    sent.clear()
    assert handle({"jsonrpc": "2.0", "id": 2, "method": "shutdown",
                   "params": None}, sent.append) is True
    assert sent[0]["id"] == 2 and sent[0]["result"] is None, sent
    assert handle({"jsonrpc": "2.0", "method": "exit",
                   "params": None}, sent.append) is False
    print("lsp: handle ok")


def _frame(obj) -> bytes:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(data) + data


def _parse_frames(data: bytes):
    msgs = []
    pos = 0
    while pos < len(data):
        end = data.find(b"\r\n\r\n", pos)
        if end < 0:
            break
        length = 0
        for line in data[pos:end].decode("utf-8", "replace").split("\r\n"):
            key, _, value = line.partition(":")
            if key.strip().lower() == "content-length":
                length = int(value.strip())
        start = end + 4
        body = data[start:start + length]
        if len(body) < length:
            break
        msgs.append(json.loads(body.decode("utf-8")))
        pos = start + length
    return msgs


def test_stdio_server():
    payload = b"".join([
        _frame({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"capabilities": {}}}),
        _frame({"jsonrpc": "2.0", "method": "initialized", "params": {}}),
        _frame({"jsonrpc": "2.0", "method": "textDocument/didOpen",
                "params": {"textDocument": {"uri": "file:///t.anastasia",
                                            "text": BROKEN_SRC}}}),
        _frame({"jsonrpc": "2.0", "id": 2, "method": "shutdown",
                "params": None}),
        _frame({"jsonrpc": "2.0", "method": "exit", "params": None}),
    ])
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "anastasia.cli", "lsp"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, cwd=ROOT, env=env,
    )
    try:
        out, err = proc.communicate(payload, timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise AssertionError("LSP-сервер не завершился по exit")
    assert proc.returncode == 0, (proc.returncode, err)
    msgs = _parse_frames(out)
    assert any(m.get("id") == 1 and "capabilities" in m.get("result", {})
               for m in msgs), msgs
    pubs = [m for m in msgs
            if m.get("method") == "textDocument/publishDiagnostics"]
    assert pubs and pubs[0]["params"]["diagnostics"], msgs
    assert pubs[0]["params"]["diagnostics"][0]["severity"] == 1, pubs
    assert any(m.get("id") == 2 for m in msgs), msgs
    print("lsp: stdio server ok")


def test_read_write_message():
    import io
    buf = io.BytesIO()
    write_message(buf, {"jsonrpc": "2.0", "id": 7, "result": None})
    buf.seek(0)
    assert read_message(buf) == {"jsonrpc": "2.0", "id": 7, "result": None}
    assert read_message(buf) is None
    print("lsp: read/write message ok")


def test_completions():
    """Тест автодополнения: ключевые слова + идентификаторы документа."""
    from anastasia.lsp import _collect_symbols, _make_completion_item, _KEYWORDS

    test_text = """module t

func helper(x: Int) -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return x * 2
}

func main() -> Int
  effects: Pure
  requires: true
  ensures: true
{
    return helper(21)
}
"""
    symbols = _collect_symbols(test_text)
    assert "helper" in symbols
    assert "main" in symbols
    assert "x" in symbols
    assert "Int" in symbols

    item = _make_completion_item("helper", kind=3)
    assert item["label"] == "helper"
    assert item["kind"] == 3

    # Ключевые слова доступны.
    assert "func" in _KEYWORDS
    assert "return" in _KEYWORDS

    print("lsp: completions ok")


def main():
    test_analyze_text()
    test_to_lsp_diagnostics()
    test_handle()
    test_read_write_message()
    test_completions()
    test_stdio_server()
    print("ALL OK")


if __name__ == "__main__":
    main()
