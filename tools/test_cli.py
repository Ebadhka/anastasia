# -*- coding: utf-8 -*-
"""Смоук-тест CLI: check / run / rust на реальном примере.

run и rust сверяются между собой (VM и Rust-бэкенд должны дать один
результат); rust-часть пропускается, если rustc недоступен.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo.anastasia"


def run_cli(args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "anastasia.cli", *args],
        capture_output=True, text=True, encoding="utf-8",
        cwd=str(ROOT), env=env,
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

    # 3. verify: доказательство обязательств (demo: add доказан,
    #    fact — нелинейное умножение => unknown с详细描述ной ошибкой).
    proc = run_cli(["verify", str(DEMO)])
    if proc.returncode != 1:
        print("FAIL: verify demo вернул", proc.returncode,
              proc.stdout, proc.stderr)
        return 1
    if "proven  add" not in proc.stdout:
        print("FAIL: add должен быть доказан:", proc.stdout)
        return 1
    # fact теперь выводит структурированную ошибку с описанием
    if "fact:" not in proc.stdout or "не доказана" not in proc.stdout:
        print("FAIL: fact должен показать ошибку:", proc.stdout)
        return 1
    if "proven  main" not in proc.stdout:
        print("FAIL: main должен быть доказан через контракты:", proc.stdout)
        return 1
    print("PASS: verify demo")
    proven_src = """
module t_verify_ok

func nonneg(n: Int) -> Int
  effects: Pure
  requires: n >= 0
  ensures: result >= 0
{
    return n
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "ok.anastasia"
        src.write_text(proven_src, encoding="utf-8")
        proc = run_cli(["verify", str(src)])
        if proc.returncode != 0 or "доказано 1, неизвестно 0" not in proc.stdout:
            print("FAIL: verify ok вернул", proc.returncode,
                  proc.stdout, proc.stderr)
            return 1
    print("PASS: verify ok")

    # 4. rust: транслировать, скомпилировать, сравнить вывод с VM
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