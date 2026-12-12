"""Прогон всего регрессионного набора: tools/test_*.py.

Каждый тест — отдельный процесс; вывод печатается как есть.
Код выхода 0 только если все тесты прошли.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = sorted((ROOT / "tools").glob("test_*.py"))


def main() -> int:
    failed = []
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for t in TESTS:
        print(f"=== {t.name} ===")
        proc = subprocess.run(
            [sys.executable, str(t)],
            capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env,
        )
        print(proc.stdout, end="")
        if proc.returncode != 0:
            print(proc.stderr, end="", file=sys.stderr)
            failed.append(t.name)
        print()
    if failed:
        print(f"FAIL: {', '.join(failed)}")
        return 1
    print(f"ALL PASS ({len(TESTS)} тестов)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())