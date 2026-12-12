# -*- coding: utf-8 -*-
"""Смоук-тест CLI: check / run / rust на реальном примере.

run и rust сверяются между собой (VM и Rust-бэкенд должны дать один
результат); rust-часть пропускается, если rustc недоступен.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo.axiom"


def run_cli(args):
    return subprocess.run(
        [sys.executable, "-m", "axiomc.cli", *args],
        capture_output=True, text=True, encoding="utf-8",
        cwd=str(ROOT),
    )


def main() -> int:
    # 1. check: успешная проверка типов
    proc = run_cli(["check", str(DEMO)])
    if proc.returncode != 0 or "check ok" not in proc.stdout:
        print("FAIL: check вернул", proc.returncode, proc.stdout, proc.stderr)
        return 1
    print("PASS: check")

    # 2. run: результат интерпретатора
    proc = run_cli(["run", str(DEMO)])
    if proc.returncode != 0:
        print("FAIL: run вернул", proc.returncode, proc.stdout, proc.stderr)
        return 1
    vm_out = proc.stdout.strip()
    print(f"PASS: run -> {vm_out!r}")

    # 3. rust: транслировать, скомпилировать, сравнить вывод с VM
    rustc = shutil.which("rustc")
    if rustc is None:
        print("SKIP: rustc не найден")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        rs = Path(tmp) / "main.rs"
        exe = Path(tmp) / ("main.exe" if sys.platform == "win32" else "main")
        proc = run_cli(["rust", str(DEMO), "-o", str(rs)])
        if proc.returncode != 0:
            print("FAIL: rust вернул", proc.returncode, proc.stdout, proc.stderr)
            return 1
        proc = subprocess.run(
            [rustc, "--edition", "2021", "-o", str(exe), str(rs)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            print("FAIL: rustc-компиляция:", proc.stderr)
            return 1
        proc = subprocess.run([str(exe)], capture_output=True, text=True)
        if proc.stdout.strip() != vm_out:
            print(f"FAIL: расхождение: VM {vm_out!r}, Rust {proc.stdout.strip()!r}")
            return 1
    print(f"PASS: rust (вывод совпадает: {vm_out!r})")
    return 0


if __name__ == "__main__":
    sys.exit(main())