"""Загрузчик модулей: разрешение `import` и слияние в единое AST.

Согласно plans/B11-modules.md импорт разрешается на уровне AST до
проверки типов и исполнения. Результат — единое плоское дерево
объявлений, которое VM, тайп-чекер и Rust-эмиттер видят без изменений.

Правила слияния:
1. `import m` привязывает модуль `m` к локальному имени `m`;
   `import m as a` — к `a`. Файл-источник: `<m>.anastasia` рядом с
   импортирующим файлом (рекурсивно).
2. Объявления импортированного модуля переименовываются в
   `префикс__имя` (функции, enum/struct-типы; поля и варианты не
   затрагиваются).
3. Ссылки `префикс.сущность` переписываются в прямые
   `префикс__сущность`: в цепочках полей (корень переписывается,
   если он совпадает с именем импорта), в qualified-типах
   (`let x: m.Num`, аргументы дженериков включительно) и во
   внутренних ссылках самого модуля (`double` -> `m__double`).
4. Циклы и коллизии имён — ошибки загрузки (`ModuleError`) с
   позицией строки.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Dict, List, Tuple

from .ast import (
    Module, Import, Function, EnumDecl, StructDecl, Let, TypeRef,
    Name, FieldAccess, Call, Old, BinOp, UnaryOp, Range, StructLit,
    MatchExpr, Paren, Index, VecLit, Literal,
    ExprStmt, Assign, Return, FieldAssign, If, While, For,
)
from .lexer import tokenize
from .parser import parse, ParseError


class ModuleError(Exception):
    """Ошибка загрузки: неразрешимый импорт, цикл или коллизия имён."""

    def __init__(self, message: str, line: int = 0, col: int = 0):
        super().__init__(message)
        self.line = line
        self.col = col

    def __str__(self):
        if self.line:
            return f"{self.line}:{self.col}: {self.args[0]}"
        return self.args[0]


def load(path) -> Module:
    """Загрузить модуль `path` со всеми транзитивными импортами.

    Возвращает слитое плоское дерево объявлений. Бросает `ModuleError`,
    если импорт не разрешается, обнаружен цикл или коллизия имён.
    """
    resolved = Path(path).resolve()
    if not resolved.exists():
        raise ModuleError(f"module not found: '{resolved.name}'")
    return _Loader().load(resolved)


class _Loader:
    def __init__(self):
        # Кэш разобранных модулей по абсолютному пути: файл разбирается
        # один раз, даже если импортируется из нескольких мест.
        self._parsed: Dict[Path, Module] = {}

    def load(self, root: Path) -> Module:
        return self._load_file(root, ())

    def _parse(self, path: Path) -> Module:
        if path not in self._parsed:
            source = path.read_text(encoding="utf-8")
            result = tokenize(source)
            if result.errors:
                e = result.errors[0]
                raise ModuleError(
                    f"lex error: {e.message}", e.line, e.col)
            try:
                self._parsed[path] = parse(result.tokens, source)
            except ParseError as e:
                raise ModuleError(
                    f"parse error: {e}", e.line, e.col) from e
        return self._parsed[path]

    def _load_file(self, path: Path,
                   stack: Tuple[Path, ...]) -> Module:
        if path in stack:
            raise ModuleError("import cycle", 0, 0)
        # Копия: слияние мутирует объявления (префиксы), а кэш
        # `_parsed` переиспользуется при повторных импортах.
        raw = deepcopy(self._parse(path))
        merged = Module(name=raw.name, decls=[])
        prefixes: List[str] = []
        for decl in raw.decls:
            if not isinstance(decl, Import):
                merged.decls.append(decl)
                continue
            prefix = decl.alias or decl.module
            child_path = (path.parent / f"{decl.module}.anastasia").resolve()
            if not child_path.exists():
                raise ModuleError(
                    f"module '{decl.module}' not found: expected file "
                    f"'{child_path.name}'",
                    decl.span[0], decl.span[1])
            if child_path in stack:
                raise ModuleError(
                    f"import cycle: '{decl.module}' already being loaded",
                    decl.span[0], decl.span[1])
            child = self._load_file(child_path, stack + (path,))
            # B58: selective re-export — если задан список имён,
            # импортируем только указанные объявления.
            if decl.names is not None:
                allowed = set(decl.names)
                # Имена должны быть без префикса (как в исходном модуле)
                child.decls = [
                    d for d in child.decls
                    if getattr(d, "name", None) in allowed
                ]
            _prefix_module(child.decls, prefix)
            prefixes.append(prefix)
            merged.decls.extend(child.decls)
        for prefix in prefixes:
            _rewrite_qualified(merged.decls, prefix)
        _check_duplicates(merged, prefixes)
        return merged


def _span_of(decl):
    """(line, col) объявления для диагностики — (0, 0), если нет span'а."""
    span = getattr(decl, "span", ())
    return (span[0] if span else 0, span[1] if len(span) > 1 else 0)


def _check_duplicates(module, prefixes):
    """Коллизии имён после слияния — ошибка загрузки.

    Дубли внутри одного модуля ловит тайп-чекер; загрузчику достаточно
    поймать пересечения, в которых участвует имя из импорта.
    """
    def imported(name):
        return any(name.startswith(p + "__") for p in prefixes)

    seen: Dict[str, object] = {}
    for decl in module.decls:
        name = getattr(decl, "name", None)
        if name is None:
            continue
        if name in seen and imported(name):
            line, col = _span_of(decl)
            raise ModuleError(
                f"duplicate declaration '{name}': imported name "
                f"collides with an existing declaration", line, col)
        seen.setdefault(name, decl)

    # Варианты перечислений глобальны: пересечение двух модулей —
    # ошибка загрузки с позицией объявления enum.
    owner: Dict[str, object] = {}
    for decl in module.decls:
        if not isinstance(decl, EnumDecl):
            continue
        for variant in decl.variants:
            first = owner.get(variant.name)
            if first is not None and (imported(decl.name)
                                      or imported(getattr(first, "name", ""))):
                line, col = _span_of(decl)
                raise ModuleError(
                    f"duplicate enum variant '{variant.name}': "
                    f"imported name collides", line, col)
            owner.setdefault(variant.name, decl)


def _fix_typeref(tr, rename, prefix):
    """Пересобрать TypeRef: переименовать голое имя (`rename`) и
    квалифицированную ссылку `prefix.X` -> `prefix__X` (рекурсивно в аргументах)."""
    if tr is None:
        return None
    args = [_fix_typeref(a, rename, prefix) for a in tr.args]
    name = tr.name
    if name in rename:
        name = rename[name]
    elif prefix and name.startswith(prefix + "."):
        name = prefix + "__" + name[len(prefix) + 1:]
    if name == tr.name and all(a is b for a, b in zip(args, tr.args)):
        return tr
    return TypeRef(name, args)


def _fix_expr(node, rename, prefix):
    """Пройти по выражению на месте: переименовать имена и типы.

    `rename` — голое имя -> префиксированное (внутри импортированного
    модуля); `prefix` — квалифицированные ссылки `prefix.X` -> `prefix__X`
    (в теле импортирующего модуля). Поля и варианты перечислений — строки,
    не затрагиваются.
    """
    if isinstance(node, Name):
        if node.name in rename:
            node.name = rename[node.name]
        node.ty = _fix_typeref(node.ty, rename, prefix)
    elif isinstance(node, (Literal, Call, Old, BinOp, Range, UnaryOp)):
        node.ty = _fix_typeref(getattr(node, "ty", None), rename, prefix)
        for attr in ("callee", "inner", "left", "right", "start", "end",
                     "operand"):
            if hasattr(node, attr):
                setattr(node, attr,
                        _fix_expr(getattr(node, attr), rename, prefix))
        if isinstance(node, Call):
            node.args = [_fix_expr(a, rename, prefix) for a in node.args]
    elif isinstance(node, FieldAccess):
        # `prefix.field` -> прямая ссылка на `prefix__field`
        if prefix and isinstance(node.obj, Name) \
                and node.obj.name == prefix:
            renamed = Name(prefix + "__" + node.field)
            renamed.span = node.span
            return renamed
        node.obj = _fix_expr(node.obj, rename, prefix)
    elif isinstance(node, Index):
        node.obj = _fix_expr(node.obj, rename, prefix)
        node.index = _fix_expr(node.index, rename, prefix)
    elif isinstance(node, VecLit):
        node.items = [_fix_expr(i, rename, prefix) for i in node.items]
    elif isinstance(node, StructLit):
        if node.name in rename:
            node.name = rename[node.name]
        node.fields = [(n, _fix_expr(v, rename, prefix))
                       for n, v in node.fields]
    elif isinstance(node, Paren):
        node.inner = _fix_expr(node.inner, rename, prefix)
    elif isinstance(node, MatchExpr):
        node.subject = _fix_expr(node.subject, rename, prefix)
        node.arms = [(p, _fix_expr(b, rename, prefix)) for p, b in node.arms]
    return node


def _fix_stmt(stmt, rename, prefix):
    """Пройти по statement'у на месте."""
    if isinstance(stmt, ExprStmt):
        stmt.expr = _fix_expr(stmt.expr, rename, prefix)
    elif isinstance(stmt, Let):
        stmt.ty = _fix_typeref(stmt.ty, rename, prefix)
        stmt.value = _fix_expr(stmt.value, rename, prefix)
    elif isinstance(stmt, Assign):
        stmt.value = _fix_expr(stmt.value, rename, prefix)
    elif isinstance(stmt, Return):
        if stmt.value is not None:
            stmt.value = _fix_expr(stmt.value, rename, prefix)
    elif isinstance(stmt, FieldAssign):
        stmt.value = _fix_expr(stmt.value, rename, prefix)
    elif isinstance(stmt, If):
        stmt.cond = _fix_expr(stmt.cond, rename, prefix)
        for branch in (stmt.then_branch, stmt.else_branch):
            for s in branch:
                _fix_stmt(s, rename, prefix)
    elif isinstance(stmt, While):
        stmt.cond = _fix_expr(stmt.cond, rename, prefix)
        if stmt.invariant is not None:
            stmt.invariant = _fix_expr(stmt.invariant, rename, prefix)
        for s in stmt.body:
            _fix_stmt(s, rename, prefix)
    elif isinstance(stmt, For):
        stmt.iterable = _fix_expr(stmt.iterable, rename, prefix)
        if stmt.var_ty is not None:
            stmt.var_ty = _fix_typeref(stmt.var_ty, rename, prefix)
        for s in stmt.body:
            _fix_stmt(s, rename, prefix)


def _fix_decl(decl, rename, prefix):
    """Пройти по top-level объявлению."""
    if isinstance(decl, Function):
        for param in decl.params:
            param.ty = _fix_typeref(param.ty, rename, prefix)
        decl.return_ty = _fix_typeref(decl.return_ty, rename, prefix)
        decl.requires = [_fix_expr(e, rename, prefix) for e in decl.requires]
        decl.ensures = [_fix_expr(e, rename, prefix) for e in decl.ensures]
        for s in decl.body:
            _fix_stmt(s, rename, prefix)
    elif isinstance(decl, StructDecl):
        for field in decl.fields:
            field.ty = _fix_typeref(field.ty, rename, prefix)
        if decl.invariant is not None:
            decl.invariant = _fix_expr(decl.invariant, rename, prefix)
    elif isinstance(decl, EnumDecl):
        for variant in decl.variants:
            variant.fields = [_fix_typeref(t, rename, prefix)
                               for t in variant.fields]
    elif isinstance(decl, Let):
        decl.ty = _fix_typeref(decl.ty, rename, prefix)
        decl.value = _fix_expr(decl.value, rename, prefix)


def _prefix_module(decls, prefix):
    """Переименовать top-level объявления `decls` в `prefix__имя` и
    переписать внутренние ссылки на них.

    Поля структур и варианты перечислений не затрагиваются: они
    доступны через qualified-ссылку на тип, а не в плоском имени.
    """
    mapping = {}
    for decl in decls:
        if isinstance(decl, (Function, EnumDecl, StructDecl, Let)):
            new = f"{prefix}__{decl.name}"
            mapping[decl.name] = new
            decl.name = new
    if not mapping:
        return
    for decl in decls:
        _fix_decl(decl, mapping, "")


def _rewrite_qualified(decls, prefix):
    """Переписать квалифицированные ссылки `prefix.сущность` в прямые
    `prefix__сущность`: корни цепочек полей и qualified-типы."""
    for decl in decls:
        _fix_decl(decl, {}, prefix)


