"""Тесты машиночитаемых диагностик (anastasia/diagnostics.py, B14.1).

Проверяем единый формат {file, line, col, severity, source, message}:
юнит-тесты конвертеров и CLI-смоук `check --json` / `verify --json`.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from anastasia.diagnostics import (
    Diag, from_module_error, from_typer, from_verifier, to_json,
)
from anastasia.loader import ModuleError
from anastasia.typer import Diagnostic
from anastasia.verifier import ProofResult

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo.anastasia"
BROKEN = ROOT / "examples" / "broken.anastasia"


def run_cli(args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "anastasia.cli", *args],
        capture_output=True, text=True, encoding="utf-8",
        cwd=str(ROOT), env=env,
    )


def test_from_typer():
    d = from_typer([Diagnostic(3, 7, "плохо", warning=False),
                    Diagnostic(4, 1, "мелочь", warning=True)], "f.anastasia")
    assert d[0] == Diag("f.anastasia", 3, 7, "error", "type", "плохо"), d[0]
    assert d[1].severity == "warning" and d[1].source == "type", d[1]
    print("diagnostics: from_typer ok")


def test_from_module_error():
    e = ModuleError("parse error: ожидалось ')'", 12, 4)
    d = from_module_error(e, "f.anastasia")
    assert d[0].source == "parse" and d[0].line == 12 and d[0].col == 4, d[0]
    e2 = ModuleError("module not found: 'x'")
    d2 = from_module_error(e2, "f.anastasia")
    assert d2[0].source == "module" and d2[0].severity == "error", d2[0]
    print("diagnostics: from_module_error ok")


def test_from_verifier_and_json():
    results = [
        ProofResult("ok_fn", True, "requires => ensures", (5, 1)),
        ProofResult("fact", False, "сохранность не доказана", (9, 1)),
    ]
    d = from_verifier(results, "f.anastasia")
    assert len(d) == 1 and d[0].severity == "warning", d
    assert d[0].source == "verify" and d[0].line == 9, d[0]
    parsed = json.loads(to_json(d))
    assert parsed == [{"file": "f.anastasia", "line": 9, "col": 1,
                       "severity": "warning", "source": "verify",
                       "message": "fact: сохранность не доказана",
                       "detail": []}], parsed
    print("diagnostics: from_verifier/to_json ok")


def test_cli_check_json():
    proc = run_cli(["check", "--json", str(BROKEN)])
    assert proc.returncode == 1, (proc.returncode, proc.stdout, proc.stderr)
    items = json.loads(proc.stdout)
    assert items, items
    assert all(i["severity"] == "error" and i["source"] == "type"
               for i in items), items
    assert all(i["line"] > 0 and i["file"].endswith("broken.anastasia")
               for i in items), items
    print(f"diagnostics: check --json broken ok ({len(items)} ошибок)")


def test_cli_check_json_clean():
    proc = run_cli(["check", "--json", str(DEMO)])
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    assert json.loads(proc.stdout) == [], proc.stdout
    print("diagnostics: check --json clean ok")


def test_cli_verify_json():
    proc = run_cli(["verify", "--json", str(DEMO)])
    assert proc.returncode == 1, (proc.returncode, proc.stdout, proc.stderr)
    items = json.loads(proc.stdout)
    assert items and all(i["source"] == "verify" for i in items), items
    assert all(i["severity"] == "warning" for i in items), items
    assert any(i["message"].startswith("fact:") for i in items), items
    assert not any(i["message"].startswith("add:") for i in items), items
    assert not any(i["message"].startswith("main:") for i in items), items
    print(f"diagnostics: verify --json ok ({len(items)} warnings)")


def test_cli_parse_error_json():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "bad.anastasia"
        src.write_text("module bad\nfunc f( -> Int\n{\n}\n",
                       encoding="utf-8")
        proc = run_cli(["check", "--json", str(src)])
    assert proc.returncode == 1, (proc.returncode, proc.stdout, proc.stderr)
    items = json.loads(proc.stdout)
    assert len(items) == 1 and items[0]["source"] == "parse", items
    assert items[0]["severity"] == "error", items
    print("diagnostics: parse error --json ok")


def test_type_mismatch_with_hint():
    """type_mismatch_with_hint даёт автоматическую подсказку."""
    sys.path.insert(0, str(ROOT))
    from anastasia.typer import TypeError_
    # Числа — подсказка о явном преобразовании
    err = TypeError_.type_mismatch(
        1, 1, "Int", "Decimal", context={"привязка": "x"})
    assert err.suggestion is not None
    assert "преобразование" in err.suggestion.lower()
    # Str -> Char — подсказка о длине
    err2 = TypeError_.type_mismatch(
        1, 1, "Char", "Str", context={})
    assert err2.suggestion is not None
    assert "длин" in err2.suggestion.lower()
    # Пример исправленного кода
    err3 = TypeError_.type_mismatch(
        1, 1, "Int", "Str", context={"привязка": "s"})
    assert err3.example is not None
    assert "int(" in err3.example
    assert "s" in err3.example
    print("✓ test_type_mismatch_with_hint")


def main():
    test_from_typer()
    test_from_module_error()
    test_from_verifier_and_json()
    test_cli_check_json()
    test_cli_check_json_clean()
    test_cli_verify_json()
    test_cli_parse_error_json()
    test_type_mismatch_with_hint()
    print("ALL OK")


if __name__ == "__main__":
    main()
