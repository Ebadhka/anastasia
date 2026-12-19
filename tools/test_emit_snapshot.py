# -*- coding: utf-8 -*-
"""Снимки кодогенерации (golden-тесты): Anastasia -> Rust должен быть стабилен.

Каждый пример транслируется в Rust и сравнивается с эталонным снимком в
tools/golden/<name>.rs. Расхождение — фейл (регрессия кодогенерации).

Обновить снимки после осознанного изменения эмиттера:
    python tools/test_emit_snapshot.py --update
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anastasia.lexer import tokenize
from anastasia.parser import parse
from anastasia.rust import transpile

GOLDEN_DIR = ROOT / "tools" / "golden"
EXAMPLES = ["demo.anastasia", "indexing.anastasia", "ranges.anastasia", "indexing_str.anastasia"]


def load_anastasia(path: Path):
    res = tokenize(path.read_text(encoding="utf-8"))
    if res.errors:
        raise SystemExit(f"lex errors in {path.name}: {res.errors}")
    return parse(res.tokens, path.read_text(encoding="utf-8"))


def run(update: bool) -> int:
    failed = []
    for name in EXAMPLES:
        src_path = ROOT / "examples" / name
        module = load_anastasia(src_path)
        rust = transpile(module)
        golden_path = GOLDEN_DIR / (src_path.stem + ".rs")
        if update or not golden_path.exists():
            existed = golden_path.exists()
            GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
            golden_path.write_text(rust, encoding="utf-8")
            action = "обновлён" if existed else "создан"
            print(f"[update] {name} -> {golden_path.name} ({action})")
            continue
        expected = golden_path.read_text(encoding="utf-8")
        if rust != expected:
            print(f"FAIL: снимок рассинхронизирован: {name}")
            print("  запустите 'python tools/test_emit_snapshot.py --update' "
                  "если изменение эмиттера осознанное")
            failed.append(name)
        else:
            print(f"PASS: снимок совпадает ({name})")
    return 1 if failed else 0


def main() -> int:
    update = "--update" in sys.argv
    return run(update)


if __name__ == "__main__":
    sys.exit(main())