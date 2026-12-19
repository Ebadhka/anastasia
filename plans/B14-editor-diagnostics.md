# B14 — Редакторская интеграция: диагностика с позициями (фаза 3)

README, фаза 3: последний незакрытый пункт — «редакторская интеграция
(диагностика с позициями)». Цель — стабильный машиночитаемый формат,
который редактор (через LSP или собственный плагин) показывает на строках,
и минимальный LSP-сервер поверх него.

## Формат диагностики

Один объект — одна диагностика:

    {"file": "...", "line": 12, "col": 5, "severity": "error",
     "source": "type", "message": "..."}

- `severity`: `error` | `warning`;
- `source`: `parse` | `module` | `type` | `verify`;
- `line`/`col` — 1-based, как в текстовых диагностиках чекера;
- `verify` даёт `warning` на непроверенное обязательство (звукен, но
  не полон: `unknown` — не опровержение).

## Подэтапы

- [x] B14.1: `anastasia/diagnostics.py` — единый формат + JSON; флаги
      `--json` у `check` и `verify`; юнит-тесты и CLI-смоук
      (`tools/test_diagnostics.py`).
- [x] B14.2: минимальный LSP-сервер (`anastasia lsp`, stdio JSON-RPC):
      `initialize` / `didOpen` / `didChange` → `publishDiagnostics`;
      смоук-тест протокола (`tools/test_lsp.py`).

## Критерии

- `python -X utf8 tools/run_tests.py` зелёный на каждом подэтапе.
- Коммит на каждый подэтап: `B14.x: ...`, автор `Anastasia Dev <dev@anastasia.local>`.
