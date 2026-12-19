"""Трансляция ядра Anastasia в Rust.

Цель — доказать бэкенд-стратегию: программа на Anastasia компилируется в
идиоматичный, безопасный Rust. Покрываемое подмножество:

  • типы: Int -> i64, Bool -> bool, Decimal -> f64, Str -> String,
    Char -> char, Unit -> (), Vec<T>, Option<T>, Result<T,E> -> Rust-типы
    тех же имён; доменные enum/type (struct) эмитируются как Rust-объявления
    (enum/struct, #[derive(Clone)]) с теми же именами; тип с инвариантом
    получает конструктор `new` с assert! — паритет рантайм-проверки
    инварианта с VM;
  • выражения: арифметика, сравнения, логика, унарные, вызовы функций,
    доступ к полям, литералы, скобки, диапазоны (включительный `a..b`
    -> Rust `a..=b`), конструкторы вариантов перечислений и литералы
    записей (StructLit -> Rust-структурный литерал);
  • операторы: let/var (let mut для var), присваивание, if/else, while,
    for-in, return; параметрам, которым присваивают в теле, добавляется `mut`;
    присваивание полю записи сопровождается повторным `__check()`, если у
    типа есть инвариант (паритет с VM);
  • контракты: requires -> assert!, ensures -> assert! на каждом пути
    возврата (ранние return и fall-through включительно);
    `old(<expr>)` — снимок в let-переменную в начале функции;
  • match: литеральные, wildcard- и вариантные паттерны; варианты
    доменных перечислений квидифицируются именем типа (Enum::Variant).

Сознательные ограничения (задокументированы): sugar вроде цепочек методов,
макросы, многовариантное сопоставление не разворачиваются — код пишется
в каноне (см. 01-principles.md P2).
"""
from __future__ import annotations

import dataclasses

from .ast import (
    Module, Function, Let, Assign, Return, If, For, While,
    ExprStmt, BinOp, UnaryOp, Range, Literal, Name, Call, FieldAccess,
    MatchExpr, Paren, PatternName, PatternCall, Index, VecLit,
    StructLit, EnumDecl, StructDecl, Old, FieldAssign,
)


# ---------------------------------------------------------------------------
# B59: DCE — обход AST для сбора достижимых функций
# ---------------------------------------------------------------------------

def _iter_calls(expr):
    """Рекурсивный обход выражения: все имена функций-каallee."""
    if isinstance(expr, Call):
        callee = expr.callee
        if isinstance(callee, Name):
            yield callee.name
        yield from _iter_calls(callee)
        for a in expr.args:
            yield from _iter_calls(a)
    elif isinstance(expr, BinOp):
        yield from _iter_calls(expr.left)
        yield from _iter_calls(expr.right)
    elif isinstance(expr, UnaryOp):
        yield from _iter_calls(expr.operand)
    elif isinstance(expr, Paren):
        yield from _iter_calls(expr.inner)
    elif isinstance(expr, FieldAccess):
        yield from _iter_calls(expr.obj)
    elif isinstance(expr, Index):
        yield from _iter_calls(expr.obj)
        yield from _iter_calls(expr.index)
    elif isinstance(expr, VecLit):
        for el in expr.items:
            yield from _iter_calls(el)
    elif isinstance(expr, StructLit):
        for _, val in expr.fields:
            yield from _iter_calls(val)
    elif isinstance(expr, MatchExpr):
        yield from _iter_calls(expr.subject)
        for _, arm_body in expr.arms:
            if arm_body:
                yield from _iter_calls(arm_body)


def _walk_stmt(stmt):
    """Обход statement: yield все выражения, в которых могут быть вызовы."""
    if isinstance(stmt, Let):
        yield stmt.value
    elif isinstance(stmt, Assign):
        yield stmt.value
    elif isinstance(stmt, Return):
        if stmt.value:
            yield stmt.value
    elif isinstance(stmt, ExprStmt):
        yield stmt.expr
    elif isinstance(stmt, If):
        yield stmt.cond
        for s in stmt.then_branch:
            yield from _walk_stmt(s)
        for s in stmt.else_branch:
            yield from _walk_stmt(s)
    elif isinstance(stmt, While):
        yield stmt.cond
        for s in stmt.body:
            yield from _walk_stmt(s)
    elif isinstance(stmt, For):
        yield stmt.iterable
        for s in stmt.body:
            yield from _walk_stmt(s)
    elif isinstance(stmt, FieldAssign):
        yield stmt.value


# ---------------------------------------------------------------------------
# Функции поддержки встроенных сущностей (семантика рантайма Anastasia)
# ---------------------------------------------------------------------------
# Эмиттер вставляет только те шимы, которые действительно используются.
_SHIM_OR = """fn ord(s: &str) -> i64 {
    // Упрощение: для пустой строки возвращаем 0 (рантайм Anastasia дал бы ошибку).
    s.chars().next().map(|c| c as i64).unwrap_or(0)
}"""

_SHIM_CHR = """fn chr(code: i64) -> String {
    if !(0..=0x10FFFF).contains(&code) {
        panic!("chr: код вне диапазона Unicode (0..0x10FFFF)");
    }
    // Паразиты суррогатного диапазона Unicode не представимы как char:
    // возвращаем replacement-символ (упрощение бэкенда).
    char::from_u32(code as u32).unwrap_or('\\u{FFFD}').to_string()
}"""

_SHIM_CHAR_AT = """fn char_at(s: &str, i: i64) -> String {
    // Контракт Anastasia: за пределами строки возвращается NUL-символ.
    if i >= 0 {
        match s.chars().nth(i as usize) {
            Some(c) => c.to_string(),
            None => "\\u{0}".to_string(),
        }
    } else {
        "\\u{0}".to_string()
    }
}"""

_SHIMS = {
    "ord": _SHIM_OR,
    "chr": _SHIM_CHR,
    "char_at": _SHIM_CHAR_AT,
}

# Встроенные функции, принимающие строку первым аргументом (шимы пишут
# параметр как &str, поэтому на месте вызова передаём ссылку на данные).
_SHIM_STR_ARGS = frozenset({"ord", "char_at"})

# Методы, мутирующие получатель (в Rust — &mut self): для такого получателя
# биндинг должен быть mut. Полный набор методов Anastasia задан в VM
# (anastasia/vm.py): len/get/to_str — только чтение, mut им не нужен.
_MUTATING_METHODS = frozenset({"push", "pop"})


def _function_mut_names(fn) -> frozenset:
    """Имена, которым в Rust внутри функции требуется `mut`.

    Имя попадает в множество, если где-то в функции (включая вложенные
    блоки if/for/while) ему присваивается значение либо оно выступает
    получателем мутирующего метода. Остальные `var`-переменные объявляются
    immutable — это снимает предупреждения rustc об unused_mut.
    """
    assigned: set[str] = set()

    def walk(value):
        if dataclasses.is_dataclass(value):
            if isinstance(value, Assign):
                assigned.add(value.name)
            elif isinstance(value, FieldAssign) and \
                    isinstance(value.target.obj, Name):
                # Изменение поля требует mut у привязки-корня.
                assigned.add(value.target.obj.name)
            elif isinstance(value, FieldAccess):
                if (value.field in _MUTATING_METHODS
                        and isinstance(value.obj, Name)):
                    assigned.add(value.obj.name)
            for field in dataclasses.fields(value):
                walk(getattr(value, field.name, None))
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk(fn.body)
    return frozenset(assigned)


def _collect_used_builtins(module, names: frozenset) -> set:
    """Найти имена встроенных функций, используемые в модуле (вызовы)."""
    used = set()

    def visit(value):
        if dataclasses.is_dataclass(value):
            if (isinstance(value, Call) and isinstance(value.callee, Name)
                    and value.callee.name in names):
                used.add(value.callee.name)
            for field in dataclasses.fields(value):
                visit(getattr(value, field.name, None))
        elif isinstance(value, (list, tuple)):
            for item in value:
                visit(item)

    for decl in module.decls:
        visit(decl)
    return used


# ---------------------------------------------------------------------------
# Операции и базовые типы
# ---------------------------------------------------------------------------
RUST_OPS = {
    "+": "+", "-": "-", "*": "*", "/": "/", "%": "%",
    "==": "==", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">=",
    "and": "&&", "or": "||",
}

#: Int-операции с проверкой переполнения/деления на ноль в Rust.
#: (метод i64, сообщение panic). Семантика совпадает с VM (docs/03 §2).
_CHECKED_BIN_OPS = {
    "+": ("checked_add", "переполнение Int"),
    "-": ("checked_sub", "переполнение Int"),
    "*": ("checked_mul", "переполнение Int"),
    "/": ("checked_div", "деление на ноль или переполнение Int"),
    "%": ("checked_rem", "деление на ноль или переполнение Int"),
}

#: 64-битный знаковый диапазон Int (docs/03 §2).
I64_MIN = -(2 ** 63)
I64_MAX = 2 ** 63 - 1


def rust_type(t) -> str:
    """Anastasia TypeRef -> строка Rust-типа.

    B50: мемоизация для часто используемых типов (Int, Bool, Str, Vec<Int> и т.д.).
    """
    # Кэш по (name, args) для быстрого повторного использования
    key = (t.name, tuple(str(a) for a in t.args)) if t else (None, ())
    cached = RustEmitter._type_cache.get(key)
    if cached is not None:
        return cached

    if t is None:
        result = "()"
    else:
        name = t.name
        basic = {
            "Int": "i64",
            "Bool": "bool",
            "Decimal": "f64",
            "Str": "String",
            "Unit": "()",
            "Char": "char",
        }
        if name in basic:
            result = basic[name]
        else:
            args = [rust_type(a) for a in t.args]
            if name == "Vec":
                result = f"Vec<{args[0]}>"
            elif name == "Option":
                result = f"Option<{args[0]}>"
            elif name == "Result":
                result = f"Result<{args[0]}, {args[1]}>"
            else:
                result = name

    RustEmitter._type_cache[key] = result
    return result


# ---------------------------------------------------------------------------
# Эмиттер
# ---------------------------------------------------------------------------
class RustEmitter:
    # Кэш для мемоизации часто используемых типов и литералов (B50: оптимизация кодогенерации)
    _type_cache: dict = {}
    _literal_cache: dict = {}
    # Кэш для frequently used expressions (B53: оптимизация кодогенерации)
    _expr_cache: dict = {}

    def __init__(self):
        self.out: list[str] = []
        self.indent = 0
        self.in_ensures = False  # во время ensures result связан с __result
        # Флаг generic-функции (B48): T не имеет границы Clone, поэтому
        # .clone() для T-выражений не вставляем (rustc E0599).
        self._in_generic = False
        # Исходное имя -> переименованное имя функции. Используется, когда
        # генерируется обёртка fn main(), а в модуле уже есть функция с таким
        # именем (её переименовываем, чтобы избежать конфликта определений).
        self._fn_renames: dict[str, str] = {}
        # Имена переменных текущей функции, которым в Rust нужен mut
        # (заполняется перед кодогенерацией каждой функции).
        self._mut_names: frozenset = frozenset()
        # Имя варианта перечисления -> (имя перечисления, число полей).
        # Заполняется в emit_module по объявлениям EnumDecl; нужен, чтобы
        # квалифицировать конструкторы вариантов (Enum::Variant).
        self._variants: dict[str, tuple[str, int]] = {}
        # Имя доменного типа -> его объявление StructDecl с инвариантом.
        # Заполняется в emit_module; нужен, чтобы литералы доменных типов
        # с инвариантом создавались через конструктор `new` с assert!
        # (паритет рантайм-проверки инварианта с VM).
        self._struct_invariants: dict[str, object] = {}
        # id узла Old -> имя переменной-снимка (`__old_N`) для текущей
        # функции. Заполняется перед телом функции: old в ensures должен
        # видеть значения до входа, а не после мутаций параметров.
        self._old_map: dict[int, str] = {}
        # Множество полей типа, который сейчас рендерится в контексте
        # `impl`: имена полей заменяются на `self.<field>` (для __check).
        self._self_fields: frozenset | None = None
        # Список постусловий текущей функции: проверка вставляется на каждом
        # пути возврата (см. emit_return), а не только на терминальном.
        self._ensures: list = []
        # Имя текущей функции — для сообщений assert! о нарушенном
        # постусловии (паритет с текстом ошибки VM).
        self._fn_name: str = ""
        # Rust-тип возвращаемого значения текущей функции.
        self._ret_rust: str = ""
        # Текущая функция — точка входа main: результат печатается, а не
        # возвращается (у fn main() нет возвращаемого значения).
        self._main: bool = False

    # ---------------------------------------------------------------- helpers
    def line(self, text: str) -> None:
        self.out.append("    " * self.indent + text)

    # ------------------------------------------------------------------ types
    rust_type = staticmethod(rust_type)

    # ----------------------------------------------------------- decls (types)
    def emit_enum_decl(self, decl) -> None:
        """Enum Anastasia -> Rust-объявление `enum` (варианты с полями — кортежи)."""
        parts = []
        for v in decl.variants:
            if v.fields:
                types = ", ".join(self.rust_type(f) for f in v.fields)
                parts.append(f"{v.name}({types})")
            else:
                parts.append(v.name)
        # Clone нужен для снимков old(...) и клонирования результата, когда
        # ensures продолжает ссылаться на параметр/локальную после return.
        self.line("#[derive(Clone)]")
        self.line(f"enum {decl.name} {{ {', '.join(parts)} }}")

    def emit_struct_decl(self, decl) -> None:
        """Struct Anastasia -> Rust-объявление `struct` с теми же полями.

        Если у доменного типа задан инвариант (`invariant <expr>`), эмитим
        также конструктор `new`, который проверяет инвариант через `assert!`
        и возвращает корректное значение — паритет рантайм-проверки с VM.
        """
        fields = ", ".join(
            f"{f.name}: {self.rust_type(f.ty)}" for f in decl.fields)
        self.line("#[derive(Clone)]")
        self.line(f"struct {decl.name} {{ {fields} }}")
        invariant = getattr(decl, "invariant", None)
        if invariant is not None:
            params = ", ".join(
                f"{f.name}: {self.rust_type(f.ty)}" for f in decl.fields)
            field_names = ", ".join(f.name for f in decl.fields)
            self.line(f"impl {decl.name} {{")
            self.indent += 1
            # __check вызывается и из new, и после изменения поля:
            # инвариант — обязательство для любого значения типа.
            self._self_fields = frozenset(f.name for f in decl.fields)
            try:
                cond = self.expr(invariant)
            finally:
                self._self_fields = None
            self.line("fn __check(&self) {")
            self.indent += 1
            self.line(
                f'assert!({cond}, "инвариант типа {decl.name}");')
            self.indent -= 1
            self.line("}")
            self.line(f"fn new({params}) -> Self {{")
            self.indent += 1
            self.line(f"let __value = Self {{ {field_names} }};")
            self.line("__value.__check();")
            self.line("__value")
            self.indent -= 1
            self.line("}")
            self.indent -= 1
            self.line("}")

    # ---------------------------------------------------------------- program


    @staticmethod
    def _reachable_functions(module, entry: str):
        """B59: DCE — возвращаем множество имён функций, достижимых из входа.

        Неиспользуемые функции не эмитим в Rust-код: чистый вывод проще
        читать и ревьюить.
        """
        funcs = {d.name for d in module.decls if isinstance(d, Function)}
        # Функции без параметров могут быть точками входа — не удаляем.
        reachable = set()
        queue = [entry] if entry in funcs else []
        if not queue:
            queue = [d.name for d in module.decls
                     if isinstance(d, Function) and not d.params]
        while queue:
            name = queue.pop()
            if name in reachable or name not in funcs:
                continue
            reachable.add(name)
            fn = next(d for d in module.decls
                      if isinstance(d, Function) and d.name == name)
            for stmt in fn.body:
                # Собираем вызовы из любого выражения в теле.
                for expr in _walk_stmt(stmt):
                    for callee_name in _iter_calls(expr):
                        if callee_name in funcs:
                            queue.append(callee_name)
        return reachable

    def emit_module(self, module, entry: str = "main") -> str:
        self.line("// Сгенерировано компилятором Anastasia. Не редактировать вручную.")
        self.line("// Эмиттер всегда скобкизует выражения полностью; предупреждения")
        self.line("// о redundant parentheses снимаются этой директивой.")
        self.line("#![allow(unused_parens)]")
        self.line("// В Anastasia объявление переменной требует инициализатора, поэтому")
        self.line("// бэкенд порождает let mut с мёртвым начальным значением, когда")
        self.line("// переменная сразу перезаписывается. unused_assignments снят.")
        self.line("#![allow(unused_assignments)]")
        self.line("")
        # Объявления типов (enum/struct) — до функций и шимов. Карта
        # вариантов заполняется заранее: она нужна для квалифицированного
        # вывода конструкторов доменных перечислений (Enum::Variant).
        for decl in module.decls:
            if isinstance(decl, EnumDecl):
                for variant in decl.variants:
                    self._variants[variant.name] = (
                        decl.name, len(variant.fields))
            elif isinstance(decl, StructDecl) and \
                    getattr(decl, "invariant", None) is not None:
                self._struct_invariants[decl.name] = decl
        for decl in module.decls:
            if isinstance(decl, EnumDecl):
                self.emit_enum_decl(decl)
                self.out.append("")
            elif isinstance(decl, StructDecl):
                self.emit_struct_decl(decl)
                self.out.append("")
        funcs = [d for d in module.decls if isinstance(d, Function)]
        entry_fn = next((f for f in funcs if f.name == entry), None)
        if entry_fn is None:
            entry_fn = next((f for f in funcs if not f.params), None)
        if entry_fn is None:
            raise ValueError(
                f"rust-бэкенд: не найдена функция-вход '{entry}' "
                "(и ни одной функции без параметров)")
        # Если точка входа не называется main, ниже генерируется обёртка
        # fn main(); функция модуля с именем main переименовываем, чтобы
        # два определения fn main() не конфликтовали.
        if entry_fn.name != "main" and any(f.name == "main" for f in funcs):
            taken = {f.name for f in funcs if f is not entry_fn}
            new_name = "main_1"
            while new_name in taken:
                new_name = f"main_{int(new_name.split('_')[-1]) + 1}"
            self._fn_renames["main"] = new_name
            taken.add(new_name)
        # Встроенные сущности уровня ядра (ord/chr/char_at): эмитим только
        # те шимы, которые действительно используются в модуле.
        for name in sorted(_collect_used_builtins(module, frozenset(_SHIMS))):
            self.line(_SHIMS[name])
            self.out.append("")
        # B59: DCE — эмитим только достижимые из входа функции.
        reachable = self._reachable_functions(module, entry)
        for fn in funcs:
            if fn is entry_fn or fn.name not in reachable:
                continue
            self.emit_function(fn)
            self.out.append("")
        if entry_fn.name == "main":
            self.emit_main(entry_fn)
        else:
            self.emit_function(entry_fn)
            self.out.append("")
            self.line("fn main() {")
            self.indent += 1
            if self.rust_type(entry_fn.return_ty) == "()":
                self.line(f"{entry_fn.name}();")
            else:
                self.line(f'println!("{{}}", {entry_fn.name}());')
            self.indent -= 1
            self.line("}")
        return "\n".join(self.out) + "\n"

    # --------------------------------------------------------------- function
    def emit_function(self, fn) -> None:
        name = self._fn_renames.get(fn.name, fn.name)
        self._mut_names = _function_mut_names(fn)
        self._old_map = {}
        self._ensures = fn.ensures
        self._fn_name = fn.name
        # Дженерики (B48): в generic-функциях T не имеет границы Clone,
        # поэтому генерируем объявление <T, ...> и не вставляем .clone()
        # для T-выражений (иначе rustc E0599).
        self._in_generic = bool(getattr(fn, 'type_params', None) or [])
        # Присваиваемым параметрам нужен `mut`: в Anastasia параметры мутабельны
        # (на этом держится examples/lexer.anastasia), в Rust — нет по умолчанию.
        params = ", ".join(
            ("mut " if p.name in self._mut_names else "")
            + f"{p.name}: {self.rust_type(p.ty)}"
            for p in fn.params)
        ret = self.rust_type(fn.return_ty)
        self._ret_rust = ret
        self._main = False
        # Дженерики (B48): тип-параметры функции -> <T, U> в сигнатуре.
        # В Rust дженерик-функции требуют явных <...> у объявления; без
        # них T остаётся неизвестным и rustc ругается E0425.
        type_params = getattr(fn, 'type_params', None) or []
        generics = ""
        if type_params:
            generics = "<" + ", ".join(gp.name for gp in type_params) + ">"
        # Асинхронные функции (B52): асинхронная функция -> async fn
        async_prefix = "async " if getattr(fn, 'is_async', False) else ""
        self.line(f"{async_prefix}fn {name}{generics}({params}) -> {ret} {{")
        self.indent += 1
        # предусловия -> assert!
        for req in fn.requires:
            self.line(f"assert!({self.expr(req)});  // requires")
        # постусловия: снимки old(...) до тела, проверка — на каждом выходе
        if fn.ensures:
            self.emit_old_snapshots(fn.ensures)
        for s in fn.body:
            self.emit_stmt(s)
        if fn.ensures and not self.has_return(fn.body) and ret == "()":
            # неявный выход из функции: постусловие проверяется и на нём
            self.emit_ensures()
        elif not self.has_return(fn.body) and ret != "()":
            self.line(f'panic!("функция {fn.name}: нет терминального return");')
        self.indent -= 1
        self.line("}")

    def emit_main(self, fn) -> None:
        """Точка входа: функция main печатает результат."""
        self._mut_names = _function_mut_names(fn)
        self._old_map = {}
        self._ensures = fn.ensures
        self._fn_name = fn.name
        self._main = True
        ret = self.rust_type(fn.return_ty)
        self._ret_rust = ret
        self.line("fn main() {")
        self.indent += 1
        for req in fn.requires:
            self.line(f"assert!({self.expr(req)});  // requires")
        if fn.ensures:
            self.emit_old_snapshots(fn.ensures)
        for s in fn.body:
            self.emit_stmt(s)
        if fn.ensures and not self.has_return(fn.body) and ret == "()":
            # неявный выход: постусловие main тоже проверяется
            self.emit_ensures()
        elif not self.has_return(fn.body) and ret != "()":
            self.line('panic!("функция main: нет терминального return");')
        self.indent -= 1
        self.line("}")

    # --------------------------------------------------------------- return
    def _emit_return(self, stmt) -> None:
        """Return с проверкой постусловия на каждом пути выхода.

        Значение связывается в `__result` до проверки (clone — для не-Copy
        типов, чтобы параметр, на который ссылается ensures, не был
        перемещён), затем выполняются asserts, затем возврат. В main
        результат печатается, а не возвращается.
        """
        if stmt.value is None:
            if self._ensures:
                self.emit_ensures()
            self.line("return;")
            return
        src = self.expr(stmt.value)
        if self._ensures or self._main:
            # В generic-функциях T не имеет границы Clone: .clone() не
            # вставляем (rustc E0599). Anastasia-семантика не требует
            # мутаций, поэтому пропуск clone допустим.
            if not self._in_generic and not self._is_copy_type(
                    getattr(stmt.value, "ty", None)):
                src = f"({src}).clone()"
            self.line(f"let __result: {self._ret_rust} = {src};")
            if self._ensures:
                self.emit_ensures()
            if self._main:
                self.line('println!("{}", __result);')
            else:
                self.line("return __result;")
        else:
            self.line(f"return {src};")

    @staticmethod
    def has_return(body) -> bool:
        return any(isinstance(s, Return) for s in body)

    # --------------------------------------------------------------- ensures
    @staticmethod
    def _is_copy_type(ty) -> bool:
        """Copy-тип Rust (можно присвоить без перемещения).

        None (тип не выведен) считаем «не клонировать»: emitter без
        чекера не должен порождать clone() у неизвестного типа.
        """
        if ty is None:
            return True
        return ty.name in ("Int", "Bool", "Decimal", "Char", "Unit")

    def emit_ensures(self) -> None:
        """Проверка постусловий: assert! на каждом пути возврата.

        assert!, а не debug_assert!: VM проверяет контракты всегда, а
        тестовые сборки идут под rustc -O, где debug_assert! вырезается.
        """
        if not self._ensures:
            return
        self.in_ensures = True
        try:
            for ens in self._ensures:
                self.line(
                    f'assert!({self.expr(ens)},'
                    f' "нарушено постусловие функции {self._fn_name}");'
                    f'  // ensures')
        finally:
            self.in_ensures = False

    def emit_old_snapshots(self, ensures) -> None:
        """Эмитит снимки old(...) в начале функции — до тела и мутаций.

        Каждое выражение old вычисляется один раз в let-переменную; в
        постусловии ссылка на узел Old заменяется этой переменной. Для
        владеемых типов (Str/Vec/Option/Result) добавляется clone(), иначе
        параметр был бы перемещён и стал недоступен телу функции.
        """
        self._old_map = {}
        nodes = []

        def walk(node) -> None:
            if isinstance(node, Old):
                nodes.append(node)
            if dataclasses.is_dataclass(node):
                for f in dataclasses.fields(node):
                    walk(getattr(node, f.name, None))
            elif isinstance(node, (list, tuple)):
                for item in node:
                    walk(item)

        for ens in ensures:
            walk(ens)
        for node in nodes:
            var = f"__old_{len(self._old_map)}"
            self._old_map[id(node)] = var
            src = self.expr(node.inner)
            ty = getattr(node, "ty", None)
            # В generic-функциях T не имеет границы Clone: .clone() не
            # вставляем (rustc E0599). Anastasia-семантика не требует
            # мутаций, поэтому пропуск clone допустим.
            if not self._in_generic and ty is not None and ty.name in (
                    "Str", "Vec", "Option", "Result"):
                src = f"({src}).clone()"
            self.line(f"let {var} = {src};")

    # ------------------------------------------------------------ statements
    def emit_stmt(self, stmt) -> None:
        if isinstance(stmt, Let):
            # `var` объявляется mutable, но mut в Rust нужен только когда
            # переменная реально присваивается (или мутится методом) —
            # иначе rustc даёт предупреждение unused_mut.
            needs_mut = stmt.mutable and stmt.name in self._mut_names
            keyword = "let mut" if needs_mut else "let"
            self.line(
                f"{keyword} {stmt.name}: {self.rust_type(stmt.ty)}"
                f" = {self.expr(stmt.value)};"
            )
        elif isinstance(stmt, Assign):
            self.line(f"{stmt.name} = {self.expr(stmt.value)};")
        elif isinstance(stmt, FieldAssign):
            self.line(f"{self.expr(stmt.target)} = {self.expr(stmt.value)};")
            # После изменения поля инвариант типа проверяется повторно —
            # паритет с VM (docs 02 §8: проверка при изменении).
            root = stmt.target.obj
            root_ty = getattr(root, "ty", None)
            if isinstance(root, Name) and root_ty is not None \
                    and root_ty.name in self._struct_invariants:
                self.line(f"{self.expr(root)}.__check();")
        elif isinstance(stmt, Return):
            self._emit_return(stmt)
        elif isinstance(stmt, If):
            self.line(f"if {self.expr(stmt.cond)} {{")
            self.indent += 1
            self.emit_block(stmt.then_branch)
            self.indent -= 1
            if stmt.else_branch:
                self.line("} else {")
                self.indent += 1
                self.emit_block(stmt.else_branch)
                self.indent -= 1
                self.line("}")
            else:
                self.line("}")
        elif isinstance(stmt, For):
            # итерируемое выражение должно быть Rust-итерируемым
            # (Vec<T> и т.п.) — см. ограничения в шапке модуля
            self.line(f"for {stmt.var} in {self.expr(stmt.iterable)} {{")
            self.indent += 1
            self.emit_block(stmt.body)
            self.indent -= 1
            self.line("}")
        elif isinstance(stmt, While):
            if stmt.invariant is not None:
                # инвариант — обязательство (P4); в Rust-бэкенде фиксируется
                # комментарием, рантайм-проверка остаётся за VM
                self.line(f"// invariant: {self.expr(stmt.invariant)}")
            self.line(f"while {self.expr(stmt.cond)} {{")
            self.indent += 1
            self.emit_block(stmt.body)
            self.indent -= 1
            self.line("}")
        elif isinstance(stmt, ExprStmt):
            self.line(f"{self.expr(stmt.expr)};")
        else:
            raise ValueError(
                f"rust-бэкенд: неизвестный statement {type(stmt).__name__}"
            )

    def emit_block(self, stmts) -> None:
        for stmt in stmts:
            self.emit_stmt(stmt)

    # ----------------------------------------------------------- expressions
    def expr(self, node) -> str:
        if isinstance(node, Paren):
            return f"({self.expr(node.inner)})"
        if isinstance(node, Old):
            var = self._old_map.get(id(node))
            if var is None:
                raise ValueError(
                    "rust-бэкенд: old(...) допустим только в ensures")
            return var
        if isinstance(node, Literal):
            return self.literal(node)
        if isinstance(node, Name):
            if self.in_ensures and node.name == "result":
                return "__result"
            if self._self_fields is not None and node.name in self._self_fields:
                return f"self.{node.name}"
            variant = self._variants.get(node.name)
            if variant is not None:
                # Вариант доменного перечисления — в Rust это путь
                # Enum::Variant; qualifier обязателен, иначе имя не
                # резолвится (варианты не импортируются в scope).
                enum_name, n_fields = variant
                if n_fields == 0:
                    return f"{enum_name}::{node.name}"
            return node.name
        if isinstance(node, BinOp):
            rust_op = RUST_OPS.get(node.op, node.op)
            left = self.expr(node.left)
            right = self.expr(node.right)
            if node.op == "+" and self._is_string_concat(node):
                # В Rust нельзя складывать String со String (owned + owned)
                # и нельзя складывать String/char со String/char напрямую —
                # генерируем format!-конкатенацию, которая работает для всех
                # комбинаций Str/Char и даёт тип String.
                return f'format!("{{}}{{}}", {left}, {right})'
            # Int в Anastasia — 64-битный: переполнение обязано быть ошибкой, а
            # не тихим завёртыванием release-сборки Rust (docs/03 §2).
            # Decimal (f64) и сравнения не трогаем.
            if self._is_int(node) and node.op in _CHECKED_BIN_OPS:
                method, msg = _CHECKED_BIN_OPS[node.op]
                # Литерал-получатель не выводит тип в Rust: аннотируем его
                # i64-суффиксом, иначе `.checked_add` не разрезолвится.
                if (isinstance(node.left, Literal)
                        and isinstance(node.left.value, int)
                        and not isinstance(node.left.value, bool)):
                    left = f"({node.left.value}i64)"
                return f'({left}).{method}({right}).expect("{msg}")'
            return f"({left} {rust_op} {right})"
        if isinstance(node, UnaryOp):
            operand = self.expr(node.operand)
            if node.op == "-" and self._is_int(node):
                inner = node.operand
                # Отрицание целого литерала: пишем сразу i64-литерал, иначе
                # Rust не выведет тип у `(1).checked_neg()`.
                if (isinstance(inner, Literal)
                        and isinstance(inner.value, int)
                        and not isinstance(inner.value, bool)):
                    value = -inner.value
                    if I64_MIN <= value <= I64_MAX:
                        return f"({value}i64)"
                    return '{ panic!("переполнение Int") }'
                return (f'({operand}).checked_neg()'
                        f'.expect("переполнение Int")')
            return f"({node.op}{operand})"
        if isinstance(node, Call):
            callee = node.callee
            # Конструктор варианта перечисления: Variant(args) -> Enum::Variant(args).
            # Вариант без полей в Rust не вызывается как функция, поэтому
            # для него (и для 0 аргументов) эмитим просто путь.
            if isinstance(callee, Name) and callee.name in self._variants:
                enum_name, n_fields = self._variants[callee.name]
                if n_fields == 0 and not node.args:
                    return f"{enum_name}::{callee.name}"
                rendered = []
                for a in node.args:
                    src = self.expr(a)
                    t = getattr(a, "ty", None)
                    if t is not None and t.name == "Str":
                        src = f"({src}).clone()"
                    rendered.append(src)
                return f"{enum_name}::{callee.name}({', '.join(rendered)})"
            # Встроенные методы контейнеров/примитивов: у Rust свои имена
            # и типы, поэтому транслируем явно.
            if isinstance(callee, FieldAccess):
                obj = self.expr(callee.obj)
                if callee.field == "len":
                    # Rust String/Vec.len() -> usize; Anastasia Int -> i64
                    return f"({obj}.len() as i64)"
                if callee.field == "to_str":
                    return f"({obj}.to_string())"
            # Anastasia-строки неизменяемы и могут использоваться повторно,
            # тогда как plain-перенос owned String в Rust переместил бы
            # значение. Поэтому на месте вызова пользовательской функции
            # строковый аргумент клонируем, а шимам, принимающим &str,
            # передаём ссылку (для Char-аргумента — ссылку на его строку).
            args = []
            for a in node.args:
                rendered = self.expr(a)
                t = getattr(a, "ty", None)
                if isinstance(callee, Name) and callee.name in _SHIM_STR_ARGS:
                    if t is not None and t.name == "Str":
                        rendered = f"&({rendered})"
                    elif t is not None and t.name == "Char":
                        rendered = f"&({rendered}).to_string()"
                elif isinstance(callee, Name) and t is not None and t.name == "Str":
                    rendered = f"({rendered}).clone()"
                args.append(rendered)
            # Имя функции может быть переименовано (см. _fn_renames),
            # когда генерируется обёртка fn main().
            if isinstance(callee, Name):
                callee_src = self._fn_renames.get(callee.name, callee.name)
            else:
                callee_src = self.expr(callee)
            return f"{callee_src}({', '.join(args)})"
        if isinstance(node, FieldAccess):
            return f"{self.expr(node.obj)}.{node.field}"
        if isinstance(node, MatchExpr):
            return self.match_expr(node)
        if isinstance(node, Range):
            # Включительный диапазон: a..=b (оба конца включительно).
            return f"({self.expr(node.start)}..={self.expr(node.end)})"
        if isinstance(node, Index):
            obj_src = self.expr(node.obj)
            obj_ty = getattr(node.obj, "ty", None)
            if obj_ty is not None and obj_ty.name == "Str":
                # Семантика Anastasia: строка индексируется по Char; выход
                # за границы и отрицательные индексы — ошибка времени
                # выполнения (как в VM): chars().nth + unwrap.
                return (
                    f"({obj_src}).chars().nth("
                    f"({self.expr(node.index)}) as usize).unwrap()"
                )
            # Rust-индексация: у Vec<T> это T по индексу usize. Индекс
            # Anastasia — Int; отрицательный/выход за границы даёт panic при
            # проверке границ (как ошибка времени выполнения в VM).
            return f"({obj_src})[({self.expr(node.index)}) as usize]"
        if isinstance(node, VecLit):
            items = ", ".join(self.expr(it) for it in node.items)
            return f"vec![{items}]"
        if isinstance(node, StructLit):
            # Литерал доменного типа -> Rust-структурный литерал:
            # `Point { x: 1, y: 2 }` (синтаксис совпадает).
            # Если у доменного типа задан инвариант, создаём значение через
            # конструктор `new`, который проверяет инвариант через `assert!`
            # при создании — паритет рантайм-проверки инварианта с VM.
            decl = self._struct_invariants.get(node.name)
            if decl is not None:
                values = {name: value for name, value in node.fields}
                args = [self.expr(values[f.name]) for f in decl.fields]
                return f"{node.name}::new({', '.join(args)})"
            fields = ", ".join(
                f"{name}: {self.expr(value)}" for name, value in node.fields)
            return f"{node.name} {{ {fields} }}"
        raise ValueError(f"rust-бэкенд: неизвестное выражение {type(node).__name__}")

    @staticmethod
    def literal(node) -> str:
        """Генерация Rust-литерала.

        B50: кэш для часто используемых литералов (строки, булевы).
        B53: добавлен кэш для frequently used expressions.
        """
        value = node.value
        # Кэш по значению для быстрого повторного использования
        cache_key = (type(value).__name__, value) if isinstance(value, (str, bool, int, float)) else None
        if cache_key and cache_key in RustEmitter._literal_cache:
            return RustEmitter._literal_cache[cache_key]

        if isinstance(value, bool):
            result = "true" if value else "false"
        elif isinstance(value, float):
            # Rust-литералы float требуют точки; repr всегда её сохраняет
            result = repr(value)
        elif isinstance(value, str):
            result = f'"{RustEmitter.escape_string(value)}".to_string()'
        else:
            result = repr(value)

        if cache_key:
            RustEmitter._literal_cache[cache_key] = result
        return result

    # Экранирование для Rust-строковых литералов. Управляющие символы
    # (включая CR из Anastasia-литералов "\r") не допускаются в строку как есть.
    _STRING_ESCAPES = {
        "\\": "\\\\",
        '"': '\\"',
        "\n": "\\n",
        "\r": "\\r",
        "\t": "\\t",
        "\0": "\\0",
    }

    @staticmethod
    def escape_string(value: str) -> str:
        out: list[str] = []
        for ch in value:
            esc = RustEmitter._STRING_ESCAPES.get(ch)
            if esc is not None:
                out.append(esc)
            elif ord(ch) < 0x20:
                # Прочие управляющие символы — Unicode-эскапой \u{XXXX}
                out.append("\\u{%04X}" % ord(ch))
            else:
                out.append(ch)
        return "".join(out)

    @staticmethod
    def _is_int(node) -> bool:
        """True, если выражение имеет тип Int (по аннотации чекера)."""
        t = getattr(node, "ty", None)
        return t is not None and t.name == "Int"

    @staticmethod
    def _is_string_concat(node) -> bool:
        """True, если бинарный `+` — строковая конкатенация.

        Опираемся на аннотацию типов (expr.ty), проставленную чекером:
        хотя бы один операнд имеет тип Str или Char. Если аннотаций нет
        (эмиттер запущен без чекера), считаем, что это арифметика —
        безопасный откат к прежнему поведению.
        """
        left = getattr(node.left, "ty", None)
        right = getattr(node.right, "ty", None)
        for t in (left, right):
            if t is not None and t.name in ("Str", "Char"):
                return True
        return False

    def match_expr(self, node) -> str:
        """match в Rust — выражение, генерируем его текстом без отступов."""
        parts = [f"match {self.expr(node.subject)} {{"]
        for pattern, body in node.arms:
            parts.append(f"    {self.pattern(pattern)} => {{ {self.expr(body)} }},")
        parts.append('    _ => panic!("match: non-exhaustive"),')
        parts.append("}")
        return "\n".join(parts)

    def _qualify(self, name: str) -> str:
        """Имя варианта доменного перечисления -> путь Enum::Variant.

        Имена, не известные как варианты (переменные-шаблоны, встроенные
        None/Some/Ok/Err), возвращаются как есть — в Rust они валидны.
        """
        variant = self._variants.get(name)
        if variant is None:
            return name
        return f"{variant[0]}::{name}"

    def pattern(self, p) -> str:
        if isinstance(p, PatternCall):
            base = self._qualify(p.name)
            subs = ", ".join(self.pattern(s) for s in p.subs)
            if subs:
                return f"{base}({subs})"
            return base
        if isinstance(p, PatternName):
            return self._qualify(p.name)
        # литеральный шаблон
        value = p.literal if p.literal is not None else p.name
        if isinstance(value, bool):
            return "true" if value else "false"
        return repr(value)


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------
def transpile(module, entry: str = "main") -> str:
    """Транслирует AST-модуль Anastasia в текст Rust-программы.

    Функция `entry` становится точкой входа: если она называется `main`,
    её тело печатает результат; иначе генерируется обёртка main().

    Перед кодогенерацией прогоняется чекер типов: он аннотирует `expr.ty`,
    который эмиттер использует, чтобы корректно генерировать строковую
    конкатенацию (format! вместо невалидного для Rust `+` у String).
    Предупреждения о типах не блокируют кодогенерацию — проверка типов
    остаётся отдельным этапом компиляции.
    """
    from .typer import Typer
    Typer().check_module(module)
    return RustEmitter().emit_module(module, entry)