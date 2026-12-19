"""VM — интерпретатор ядра языка Anastasia.

Выполняет AST, построенный парсером. Реализует:
  • значения: Int, Bool, Char, Decimal, Str, Vec, Option, Result, записи;
  • привязки let/var и присваивание; запись в `let`-привязку или
    переменную цикла — ошибка времени выполнения (как в тайпере);
  • присваивание полю записи с повторной проверкой инварианта типа
    (docs 02 §8: инвариант проверяется при изменении);
  • управление: if/else, for-in, while+invariant, match, return;
  • вызовы функций (рекурсия через таблицу глобальных функций) и методов;
  • базовую проверку контрактов: requires при входе, ensures при выходе
    (постусловие видит текущие значения параметров), инварианты циклов при
    каждой проверке условия; `old(<expr>)` в ensures — снимок значения на
    входе в функцию;
  • арифметику Int в 64-битном диапазоне (переполнение — ошибка,
    деление — с отбрасыванием к нулю, семантика совпадает с Rust-бэкендом).

VM намеренно самодостаточна: это «эталон» семантики, к которому позже
сверится кодогенератор в Rust.
"""
from __future__ import annotations

import copy
import dataclasses
import decimal
from typing import Any, Dict, List, Optional

from .ast import (
    Module, Function, Param, Let, Assign, Return, If, For, While,
    ExprStmt, BinOp, UnaryOp, Range, Literal, Name, Call, FieldAccess,
    MatchExpr, Paren, Index, VecLit, EnumDecl, StructDecl, StructLit, Old,
    FieldAssign, Lambda, TraitDecl, Await,
)

decimal.getcontext().prec = 50


class AnastasiaError(Exception):
    """Ошибка времени выполнения (или проверки контракта)."""


# ---------------------------------------------------------------------------
# Базовые встроенные функции (символьный уровень)
# ---------------------------------------------------------------------------
def _builtin_ord(ch) -> int:
    """ord: Char -> Int (код точки Unicode).

    Принимает и Char, и Str: на уровне рантайма это один и тот же
    Python-str, а семантика — «ровно один символ» (проверяется по длине).
    """
    if not isinstance(ch, str) or len(ch) != 1:
        raise AnastasiaError("ord: ожидается один символ (Char/Str)")
    return ord(ch)


def _builtin_chr(code) -> str:
    """chr: Int -> Char (символ по коду; диапазон Unicode)."""
    if isinstance(code, bool) or not isinstance(code, int):
        raise AnastasiaError("chr: ожидается Int")
    if code < 0 or code > 0x10FFFF:
        raise AnastasiaError("chr: код вне диапазона Unicode (0..0x10FFFF)")
    return chr(code)


def _builtin_char_at(s, i) -> str:
    """char_at: (Str, Int) -> Str (символ по индексу).

    За пределами строки возвращает "\\x00" (NUL) — контракт, на который
    опирается examples/lexer.anastasia (проверки границ без break/continue).
    """
    if not isinstance(s, str):
        raise AnastasiaError("char_at: первый аргумент должен быть Str")
    if isinstance(i, bool) or not isinstance(i, int):
        raise AnastasiaError("char_at: второй аргумент должен быть Int")
    if 0 <= i < len(s):
        return s[i]
    return "\x00"


def _builtin_map(lst: list, f) -> list:
    """map: применяет функцию к каждому элементу списка."""
    if not isinstance(lst, list):
        raise AnastasiaError("map: первый аргумент должен быть Vec")
    return [f(x) for x in lst]


def _builtin_filter(lst: list, pred) -> list:
    """filter: оставляет элементы, предикат которых истинен."""
    if not isinstance(lst, list):
        raise AnastasiaError("filter: первый аргумент должен быть Vec")
    return [x for x in lst if pred(x)]


def _builtin_fold(lst: list, init, f):
    """fold: сворачивает список, начиная с init."""
    if not isinstance(lst, list):
        raise AnastasiaError("fold: первый аргумент должен быть Vec")
    acc = init
    for x in lst:
        acc = f(acc, x)
    return acc


def _builtin_len(x) -> int:
    """len: длина списка/строки/словаря."""
    if isinstance(x, (list, str, dict)):
        return len(x)
    raise AnastasiaError(f"len: не поддерживается для {type(x).__name__}")


BUILTINS = {
    "ord": _builtin_ord,
    "chr": _builtin_chr,
    "char_at": _builtin_char_at,
    "map": _builtin_map,
    "filter": _builtin_filter,
    "fold": _builtin_fold,
    "len": _builtin_len,
}


# ---------------------------------------------------------------------------
# Значения
# ---------------------------------------------------------------------------
class Rec:
    """Экземпляр доменного типа (запись с полями и инвариантом)."""

    def __init__(self, type_name: str, fields: Dict[str, Any]):
        self.type_name = type_name
        self.fields = fields

    def __repr__(self) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in self.fields.items())
        return f"{self.type_name}({inner})"


class Opt:
    """Значение Option<T>: Some(inner) или None."""

    def __init__(self, inner: Any):
        self.inner = inner

    def __repr__(self) -> str:
        return f"Some({self.inner!r})"


class Res:
    """Значение Result<T,E>: Ok(value) или Err(error)."""

    def __init__(self, kind: str, val: Any):
        self.kind = kind  # "Ok" | "Err"
        self.val = val

    def __repr__(self) -> str:
        return f"{self.kind}({self.val!r})"


class EnumVal:
    """Значение пользовательского перечисления: EnumVal(имя, вариант, поля)."""

    def __init__(self, enum_name: str, variant: str, fields: List[Any]):
        self.enum_name = enum_name
        self.variant = variant
        self.fields = fields

    def __repr__(self) -> str:
        if self.fields:
            inner = ", ".join(repr(v) for v in self.fields)
            return f"{self.variant}({inner})"
        return self.variant


def as_int(x: Any) -> int:
    if isinstance(x, bool) or not isinstance(x, int):
        raise AnastasiaError(f"ожидался Int, получено {type(x).__name__}")
    return x


def is_num(x: Any) -> bool:
    return isinstance(x, (int, decimal.Decimal)) and not isinstance(x, bool)


# ---------------------------------------------------------------------------
# Целочисленная арифметика (семантика Rust: backend-эталон)
# ---------------------------------------------------------------------------
I64_MIN = -(2 ** 63)
I64_MAX = 2 ** 63 - 1


def check_i64(x: int) -> int:
    """Результат обязан укладываться в 64-битный знаковый диапазон."""
    if x < I64_MIN or x > I64_MAX:
        raise AnastasiaError("переполнение Int (выход за диапазон 64-бит)")
    return x


def trunc_div(a: int, b: int) -> int:
    """Целочисленное деление с отбрасыванием к нулю (как в Rust)."""
    if b == 0:
        raise AnastasiaError("деление на ноль")
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def num_op(op: str, a: Any, b: Any) -> Any:
    """Числовая операция: Int -> 64-бит с проверкой переполнения;
    Decimal -> десятичная арифметика. Семантика совпадает с Rust-бэкендом."""
    if isinstance(a, int) and isinstance(b, int):
        if op == "+":
            return check_i64(a + b)
        if op == "-":
            return check_i64(a - b)
        if op == "*":
            return check_i64(a * b)
        if op == "/":
            # Rust: MIN / -1 — паника (checked_div), не 2^63.
            if a == I64_MIN and b == -1:
                raise AnastasiaError("переполнение Int (выход за диапазон 64-бит)")
            return check_i64(trunc_div(a, b))
        # остаток со знаком делимого (как в Rust); MIN % -1 тоже паника.
        if a == I64_MIN and b == -1:
            raise AnastasiaError("переполнение Int (выход за диапазон 64-бит)")
        return a - b * trunc_div(a, b)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        if b == 0:
            raise AnastasiaError("деление на ноль")
        return a / b
    if op == "%":
        if b == 0:
            raise AnastasiaError("деление на ноль")
        return a % b
    raise AnastasiaError(f"неизвестная операция: {op}")


# ---------------------------------------------------------------------------
# Окружение (цепочка областей видимости)
# ---------------------------------------------------------------------------
class Env:
    __slots__ = ("vars", "mutable", "parent")

    def __init__(self, parent: Optional["Env"] = None):
        self.vars: Dict[str, Any] = {}
        # Имя -> можно ли присваивать (let и переменные цикла — нельзя).
        self.mutable: Dict[str, bool] = {}
        self.parent = parent

    def get(self, name: str) -> Any:
        if name in self.vars:
            return self.vars[name]
        if self.parent is not None:
            return self.parent.get(name)
        raise AnastasiaError(f"неизвестное имя: {name}")

    def has(self, name: str) -> bool:
        try:
            self.get(name)
            return True
        except AnastasiaError:
            return False

    def set(self, name: str, value: Any) -> None:
        # присваивание существующей привязки идёт в ту область, где она есть
        if name in self.vars:
            if not self.mutable.get(name, True):
                raise AnastasiaError(
                    f"присваивание неизменяемой привязке '{name}'")
            self.vars[name] = value
            return
        if self.parent is not None and self.parent.has(name):
            self.parent.set(name, value)
            return
        raise AnastasiaError(f"присваивание неизвестному имени '{name}'")

    def define(self, name: str, value: Any, mutable: bool = True) -> None:
        self.vars[name] = value
        self.mutable[name] = mutable

    def is_mutable(self, name: str) -> bool:
        """Можно ли присваивать привязке (с учётом внешних областей)."""
        if name in self.vars:
            return self.mutable.get(name, True)
        if self.parent is not None:
            return self.parent.is_mutable(name)
        return False


class ReturnSignal(Exception):
    def __init__(self, value: Any):
        super().__init__()
        self.value = value


class BreakSignal(Exception):
    pass


class ContinueSignal(Exception):
    pass


# ---------------------------------------------------------------------------
# VM
# ---------------------------------------------------------------------------
class VM:
    def __init__(self, check_contracts: bool = True):
        self.check_contracts = check_contracts
        self.functions: Dict[str, Function] = {}
        # объявления типов: EnumDecl/StructDecl по имени (для проверок и рефлексии)
        self.types: Dict[str, Any] = {}
        # имя варианта -> (имя перечисления, Variant)
        self.variants: Dict[str, Any] = {}
        # предикаты трейтов: имя трейта -> [(имя предиката, параметры, тело)]
        self.trait_predicates: Dict[str, Any] = {}
        self.globals: Env = Env()
        # Стек снимков old(...) по вызовам функций: при входе в функцию
        # захватываются значения выражений old из ensures, чтобы постусловие
        # видело состояние до тела. Стек нужен из-за рекурсии.
        self._old_stack: List[Dict[int, Any]] = []
        # встроенные функции видны из любой области (цепочка Env)
        for name, fn in BUILTINS.items():
            self.globals.define(name, fn, mutable=False)

    # ------------------------------------------------------------------ запуск
    def run_module(self, module: Module, entry: str = "main") -> Any:
        # Собираем предикаты из трейтов
        self.trait_predicates: Dict[str, Any] = {}
        for decl in module.decls:
            if isinstance(decl, Function):
                self.functions[decl.name] = decl
            elif isinstance(decl, EnumDecl):
                self.types[decl.name] = decl
                for variant in decl.variants:
                    self.variants[variant.name] = (decl.name, variant)
            elif isinstance(decl, StructDecl):
                self.types[decl.name] = decl
            elif isinstance(decl, TraitDecl):
                # Собираем предикаты трейта: [(имя, параметры, тело)]
                preds = []
                for pred_name, pred_params, pred_body in decl.predicates:
                    preds.append((pred_name, pred_params, pred_body))
                    # Регистрируем предикат как функцию для вызова
                    self._register_predicate(pred_name, pred_params, pred_body)
                self.trait_predicates[decl.name] = preds
        # функция с именем entry как точка входа (если задана)
        if entry in self.functions:
            return self.call_function(self.functions[entry], [])
        # иначе — первое объявление top-level без параметров
        for decl in module.decls:
            if isinstance(decl, Function) and not decl.params:
                return self.call_function(decl, [])
        raise AnastasiaError(f"нет функции-входа '{entry}'")

    # --------------------------------------------------------------- предикаты
    def _register_predicate(self, name: str, params: List[str], body):
        """Регистрирует предикат трейта как вызываемую функцию."""
        # Создаём Function из тела предиката
        # Тело предиката — это выражение, оборачиваем в Return
        from anastasia.ast import Return
        fn = Function(
            name=name,
            params=[Param(p, None) for p in params],
            return_ty=None,
            effects=None,
            requires=[],
            ensures=[],
            body=[Return(body)],
        )
        self.functions[name] = fn

    # --------------------------------------------------------------- функции
    def call_function(self, fn: Function, args: List[Any]) -> Any:
        if len(args) != len(fn.params):
            raise AnastasiaError(
                f"функция {fn.name}: ожидает {len(fn.params)} аргументов, "
                f"получено {len(args)}"
            )
        # проверка предусловий
        env = Env(self.globals)
        for p, a in zip(fn.params, args):
            env.define(p.name, a)
        if self.check_contracts:
            for req in fn.requires:
                if not self.eval_expr(req, env):
                    raise AnastasiaError(f"нарушено предусловие функции {fn.name}")
        # Снимок old(...) — до выполнения тела (после requires: отклонённый
        # вызов не должен вычислять постусловия). Стек — из-за рекурсии.
        old_values = None
        if self.check_contracts and fn.ensures:
            old_values = self._snapshot_old(fn.ensures, env)
        if old_values is not None:
            self._old_stack.append(old_values)
        try:
            result = None
            try:
                for stmt in fn.body:
                    self.exec_stmt(stmt, env)
            except ReturnSignal as r:
                result = r.value
            # проверка постусловий
            if self.check_contracts:
                env_after = Env(self.globals)
                env_after.define("result", result)
                # Постусловие видит ТЕКУЩИЕ значения параметров: тело могло
                # их изменить. Состояние до входа — только через old(...).
                for p in fn.params:
                    env_after.define(p.name, env.get(p.name))
                for ens in fn.ensures:
                    if not self.eval_expr(ens, env_after):
                        raise AnastasiaError(
                            f"нарушено постусловие функции {fn.name}")
            return result
        finally:
            if old_values is not None:
                self._old_stack.pop()

    def _snapshot_old(self, ensures: List[Any], env: Env) -> Dict[int, Any]:
        """Захватить значения всех old(<expr>) из ensures при входе.

        Ключ — id узла Old (AST функции живёт весь вызов). Значения
        копируются, чтобы последующие мутации контейнеров не меняли снимок.
        """
        nodes: List[Old] = []

        def walk(node: Any) -> None:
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
        values: Dict[int, Any] = {}
        for node in nodes:
            values[id(node)] = copy.deepcopy(self.eval_expr(node.inner, env))
        return values

    def _check_loop_invariant(self, stmt: "While", env: Env) -> None:
        """Проверяет инвариант цикла перед каждой проверкой условия.

        Инвариант обязан быть истинным при входе в цикл, после каждой
        итерации тела и на выходе из цикла (в том числе через break).
        """
        if stmt.invariant is not None and self.check_contracts:
            if not self.eval_expr(stmt.invariant, env):
                raise AnastasiaError("нарушено инвариант цикла")

    # ------------------------------------------------------------- statements
    def exec_stmt(self, stmt: Any, env: Env) -> None:
        if isinstance(stmt, Let):
            value = self.eval_expr(stmt.value, env)
            env.define(stmt.name, value, mutable=stmt.mutable)
            return
        if isinstance(stmt, Assign):
            value = self.eval_expr(stmt.value, env)
            env.set(stmt.name, value)
            return
        if isinstance(stmt, FieldAssign):
            target = stmt.target
            # Вложенные поля не поддерживаем: иначе неясно, инвариант
            # какой записи перепроверять после изменения.
            if not isinstance(target.obj, Name):
                raise AnastasiaError(
                    "присваивание вложенному полю не поддерживается")
            root = target.obj.name
            if env.has(root) and not env.is_mutable(root):
                raise AnastasiaError(
                    f"присваивание полю неизменяемой привязки '{root}'")
            obj = self.eval_expr(target.obj, env)
            value = self.eval_expr(stmt.value, env)
            if isinstance(obj, Rec):
                if target.field not in obj.fields:
                    raise AnastasiaError(
                        f"поле не найдено: {target.field} у {obj.type_name}")
                obj.fields[target.field] = value
                # Инвариант проверяется при каждом изменении (docs 02 §8,
                # docs 04 §2.3): некорректное значение не должно остаться.
                self.check_type_invariant(obj.type_name, obj.fields, env)
            elif isinstance(obj, dict):
                obj[target.field] = value
            else:
                raise AnastasiaError(
                    f"присваивание поля не для {type(obj).__name__}")
            return
        if isinstance(stmt, Return):
            value = None if stmt.value is None else self.eval_expr(stmt.value, env)
            raise ReturnSignal(value)
        if isinstance(stmt, If):
            if self.eval_expr(stmt.cond, env):
                for s in stmt.then_branch:
                    self.exec_stmt(s, env)
            else:
                for s in stmt.else_branch:
                    self.exec_stmt(s, env)
            return
        if isinstance(stmt, For):
            iterable = self.eval_expr(stmt.iterable, env)
            for item in iterable:
                # Переменная цикла неизменяема (как `let` в Rust/тайпере).
                env.define(stmt.var, item, mutable=False)
                try:
                    for s in stmt.body:
                        self.exec_stmt(s, env)
                except BreakSignal:
                    break
                except ContinueSignal:
                    continue
            return
        if isinstance(stmt, While):
            while True:
                self._check_loop_invariant(stmt, env)
                if not self.eval_expr(stmt.cond, env):
                    break
                try:
                    for s in stmt.body:
                        self.exec_stmt(s, env)
                except BreakSignal:
                    break
                except ContinueSignal:
                    continue
            return
        if isinstance(stmt, ExprStmt):
            self.eval_expr(stmt.expr, env)
            return
        raise AnastasiaError(f"неизвестный statement: {type(stmt).__name__}")

    # ------------------------------------------------------------- expressions
    def eval_expr(self, expr: Any, env: Env) -> Any:
        if isinstance(expr, Paren):
            return self.eval_expr(expr.inner, env)
        if isinstance(expr, Literal):
            return expr.value
        if isinstance(expr, VecLit):
            return [self.eval_expr(it, env) for it in expr.items]
        if isinstance(expr, Old):
            if not self._old_stack:
                raise AnastasiaError("old(...) допустим только в ensures")
            saved = self._old_stack[-1]
            if id(expr) not in saved:
                raise AnastasiaError("old(...) допустим только в ensures")
            return saved[id(expr)]
        if isinstance(expr, Name):
            if env.has(expr.name):
                return env.get(expr.name)
            # юнит-вариант перечисления (без полей) — значение само по себе
            if expr.name in ("None",):
                return Opt(None)
            if expr.name in self.variants:
                enum_name, variant = self.variants[expr.name]
                if not variant.fields:
                    return EnumVal(enum_name, variant.name, [])
            raise AnastasiaError(f"неизвестное имя: {expr.name}")
        if isinstance(expr, StructLit):
            return self.eval_struct_lit(expr, env)
        if isinstance(expr, BinOp):
            return self.eval_binop(expr, env)
        if isinstance(expr, UnaryOp):
            return self.eval_unary(expr, env)
        if isinstance(expr, Await):
            # B52: await — синхронное ожидание в текущей модели VM.
            # Асинхронность не реализуем: вычисляем inner как синхронное
            # выражение (await разворачивает результат).
            return self.eval_expr(expr.inner, env)
        if isinstance(expr, Range):
            return self.eval_range(expr, env)
        if isinstance(expr, Call):
            return self.eval_call(expr, env)
        if isinstance(expr, FieldAccess):
            return self.eval_field(expr, env)
        if isinstance(expr, Index):
            return self.eval_index(expr, env)
        if isinstance(expr, MatchExpr):
            return self.eval_match(expr, env)
        if isinstance(expr, Lambda):
            return self.eval_lambda(expr, env)
        raise AnastasiaError(f"неизвестное выражение: {type(expr).__name__}")

    def eval_lambda(self, expr: Lambda, env: Env) -> Any:
        """Создание лямбды (замыкания)."""
        from anastasia.ast import Lambda
        params = expr.params
        body = expr.body
        
        def closure(*args):
            # Создание нового окружения с параметрами (capture parent)
            closure_env = Env(env)
            for i, (name, _) in enumerate(params):
                if i < len(args):
                    closure_env.define(name, args[i], mutable=False)
            return self.eval_expr(body, closure_env)
        
        return closure

    def eval_index(self, expr: Index, env: Env) -> Any:
        """Индексация: obj[index].

        Строка -> Char (односимвольная строка); Vec -> элемент.
        Отрицательные индексы и выход за границы — ошибка времени
        выполнения (семантика как у Rust: без молчаливого wrap-around).
        """
        obj = self.eval_expr(expr.obj, env)
        idx = self.eval_expr(expr.index, env)
        if isinstance(idx, bool) or not isinstance(idx, int):
            raise AnastasiaError(f"индекс должен быть Int, получено {type(idx).__name__}")
        if isinstance(obj, str):
            if idx < 0 or idx >= len(obj):
                raise AnastasiaError(f"индекс за пределами строки: {idx}")
            return obj[idx]
        if isinstance(obj, list):
            if idx < 0 or idx >= len(obj):
                raise AnastasiaError(f"индекс за пределами вектора: {idx}")
            return obj[idx]
        raise AnastasiaError(f"индексация не поддерживается для {type(obj).__name__}")

    def eval_binop(self, expr: BinOp, env: Env) -> Any:
        op = expr.op
        left = self.eval_expr(expr.left, env)
        right = self.eval_expr(expr.right, env)
        # логические операции над булевыми
        if op == "and" or op == "&&":
            return bool(left) and bool(right)
        if op == "or" or op == "||":
            return bool(left) or bool(right)
        # сравнения
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        if op in ("<", "<=", ">", ">="):
            if not is_num(left) or not is_num(right):
                raise AnastasiaError(f"сравнение не для чисел: {left!r} {op} {right!r}")
            if op == "<":
                return left < right
            if op == "<=":
                return left <= right
            if op == ">":
                return left > right
            return left >= right
        # арифметика: int -> 64-бит с проверкой переполнения, Decimal -> decimal
        if op == "+":
            # Смешивать числа и строки нельзя — неявного приведения нет
            # (спецификация: "1" не Int; Rust-бэкенд не выразит i64 + &str).
            if is_num(left) and is_num(right):
                return num_op(op, left, right)
            if isinstance(left, str) and isinstance(right, str):
                return left + right
            raise AnastasiaError(f"нельзя сложить: {left!r} + {right!r}")
        if op in ("-", "*", "/", "%"):
            if not is_num(left) or not is_num(right):
                raise AnastasiaError(f"операция не для чисел: {left!r} {op} {right!r}")
            return num_op(op, left, right)
        raise AnastasiaError(f"неизвестная операция: {op}")

    def eval_unary(self, expr: UnaryOp, env: Env) -> Any:
        val = self.eval_expr(expr.operand, env)
        if expr.op == "-":
            if isinstance(val, int):
                return check_i64(-val)
            return -val
        if expr.op == "!":
            return not val
        raise AnastasiaError(f"неизвестная унарная операция: {expr.op}")

    def eval_range(self, expr, env: Env) -> Any:
        """Целочисленный диапазон start..end — включительный с двух сторон."""
        start = self.eval_expr(expr.start, env)
        end = self.eval_expr(expr.end, env)
        if isinstance(start, bool) or not isinstance(start, int):
            raise AnastasiaError(f"начало диапазона должно быть Int, получено {type(start).__name__}")
        if isinstance(end, bool) or not isinstance(end, int):
            raise AnastasiaError(f"конец диапазона должно быть Int, получено {type(end).__name__}")
        # Включительный диапазон: end + 1. Пустой (start > end) — ноль итераций.
        return range(start, end + 1)

    def eval_call(self, expr: Call, env: Env) -> Any:
        callee = expr.callee
        args = [self.eval_expr(a, env) for a in expr.args]
        # метод: obj.method(args)
        if isinstance(callee, FieldAccess):
            base = self.eval_expr(callee.obj, env)
            method = callee.field
            return self.dispatch_method(base, method, args)
        # конструкторы встроенных перечислений Option/Result
        if isinstance(callee, Name) and callee.name in ("Some", "Ok", "Err"):
            if len(args) != 1:
                raise AnastasiaError(
                    f"конструктор '{callee.name}': ожидается 1 аргумент, "
                    f"получено {len(args)}")
            if callee.name == "Some":
                return Opt(args[0])
            return Res(callee.name, args[0])
        # пользовательские перечисления: конструктор варианта
        if isinstance(callee, Name) and callee.name in self.variants:
            enum_name, variant = self.variants[callee.name]
            if len(args) != len(variant.fields):
                raise AnastasiaError(
                    f"вариант '{callee.name}': полей {len(variant.fields)}, "
                    f"получено аргументов {len(args)}")
            return EnumVal(enum_name, variant.name, args)
        if isinstance(callee, Name):
            if callee.name in self.functions:
                return self.call_function(self.functions[callee.name], args)
            if env.has(callee.name):
                fn = env.get(callee.name)
                if callable(fn):
                    return fn(*args)
            raise AnastasiaError(f"неизвестная функция: {callee.name}")
        raise AnastasiaError("неподдерживаемый вызов")

    def eval_struct_lit(self, expr: StructLit, env: Env) -> Rec:
        """Литерал доменного типа: `Name { field: expr, ... }` -> Rec."""
        fields = {name: self.eval_expr(value, env) for name, value in expr.fields}
        self.check_type_invariant(expr.name, fields, env)
        return Rec(expr.name, fields)

    def check_type_invariant(self, type_name: str, fields: Dict[str, Any],
                             env: Env) -> None:
        """Проверяет инвариант доменного типа при создании значения.

        Инвариант (`invariant <expr>` в объявлении `type`/`struct`)
        вычисляется в окружении, где каждое поле связано своим значением;
        ложный результат — ошибка времени выполнения (семантика «нельзя
        создать некорректное значение», docs/04-contracts.md §2.3).

        В отличие от requires/ensures/инвариантов цикла эта проверка не
        отключается флагом ``check_contracts``: инвариант — часть семантики
        типа (Rust-бэкенд также всегда эмитит проверку в конструкторе).
        """
        decl = self.types.get(type_name)
        invariant = getattr(decl, "invariant", None) if decl is not None else None
        if invariant is None:
            return
        check_env = Env(env)
        for name, value in fields.items():
            check_env.define(name, value, mutable=False)
        if not self.eval_expr(invariant, check_env):
            raise AnastasiaError(f"нарушен инвариант типа '{type_name}'")

    def dispatch_method(self, base: Any, method: str, args: List[Any]) -> Any:
        # встроенные методы контейнеров/примитивов
        if method == "len":
            if isinstance(base, (list, str, dict)):
                return len(base)
            raise AnastasiaError(f"len не для {type(base).__name__}")
        if method == "push":
            if isinstance(base, list):
                base.append(args[0])
                return base
            raise AnastasiaError("push не для списка")
        if method == "pop":
            if isinstance(base, list):
                return base.pop()
            raise AnastasiaError("pop не для списка")
        if method == "get":
            if isinstance(base, dict):
                return base.get(args[0])
            # Для списка — с проверкой границ, возвращает Option
            if isinstance(base, list):
                idx = args[0]
                if 0 <= idx < len(base):
                    return Opt(base[idx])
                return Opt(None)
            raise AnastasiaError("get не для записи или списка")
        if method == "to_str":
            # Int -> текстовое представление (bool исключён: это отдельный тип)
            if isinstance(base, int) and not isinstance(base, bool):
                return str(base)
            raise AnastasiaError(f"to_str не для {type(base).__name__}")
        # Методы Option<T>
        if isinstance(base, Opt):
            if method == "unwrap":
                if base.inner is not None:
                    return base.inner
                raise AnastasiaError("unwrap на None")
            if method == "unwrap_or":
                if base.inner is not None:
                    return base.inner
                return args[0]
            if method == "map":
                # func: fn(T) -> U
                if base.inner is not None:
                    return Opt(args[0](base.inner))
                return Opt(None)
            if method == "and_then":
                # func: fn(T) -> Option<U>
                if base.inner is not None:
                    return args[0](base.inner)
                return Opt(None)
            if method == "filter":
                # pred: fn(T) -> Bool
                if base.inner is not None and args[0](base.inner):
                    return base
                return Opt(None)
        # Методы Result<T, E>
        if isinstance(base, Res):
            if method == "unwrap":
                if base.kind == "Ok":
                    return base.val
                raise AnastasiaError(f"unwrap на Err({base.val})")
            if method == "unwrap_or":
                if base.kind == "Ok":
                    return base.val
                return args[0]
            if method == "unwrap_or_else":
                # func: fn(E) -> T
                if base.kind == "Ok":
                    return base.val
                return args[0](base.val)
            if method == "map":
                # func: fn(T) -> U
                if base.kind == "Ok":
                    return Res("Ok", args[0](base.val))
                return base
            if method == "map_err":
                # func: fn(E) -> F
                if base.kind == "Err":
                    return Res("Err", args[0](base.val))
                return base
            if method == "and_then":
                # func: fn(T) -> Result<U, E>
                if base.kind == "Ok":
                    return args[0](base.val)
                return base
        raise AnastasiaError(f"неизвестный метод: {method}")

    def eval_field(self, expr: FieldAccess, env: Env) -> Any:
        obj = self.eval_expr(expr.obj, env)
        if isinstance(obj, Rec):
            if expr.field in obj.fields:
                return obj.fields[expr.field]
            raise AnastasiaError(f"поле не найдено: {expr.field} у {obj.type_name}")
        if isinstance(obj, dict):
            return obj.get(expr.field)
        raise AnastasiaError(f"доступ к полю у {type(obj).__name__}")

    def eval_match(self, expr: MatchExpr, env: Env) -> Any:
        subject = self.eval_expr(expr.subject, env)
        for pattern, body in expr.arms:
            if self.match_pattern(pattern, subject):
                # связываем имена шаблона в отдельной области
                sub_env = Env(env)
                self.bind_pattern(pattern, subject, sub_env)
                return self.eval_expr(body, sub_env)
        raise AnastasiaError("match: ни один паттерн не подошёл")

    def match_pattern(self, pattern: Any, value: Any) -> bool:
        from .ast import PatternName, PatternCall
        # литеральный паттерн
        if pattern.literal is not None:
            return value == pattern.literal
        # шаблон-имя: ссылка на вариант (как в docs: `None -> fallback`)
        # или wildcard `_`. Сравнивается с тегом значения, а не связывает
        # его: иначе первый шаблон-имя всегда истинно и последующие ветви
        # match недостижимы.
        if isinstance(pattern, PatternName):
            name = pattern.name
            if name == "_":
                return True
            if isinstance(value, Opt):
                # None хранится как Opt(None): вариант определяется тем,
                # is None ли inner. Some(None) неотличим от None — принятое
                # ограничение представления, как у Option<T> в рантайме.
                return (value.inner is None) == (name == "None")
            if isinstance(value, Res):
                return value.kind == name
            if isinstance(value, EnumVal):
                return value.variant == name
            if isinstance(value, Rec):
                return value.type_name == name
            return False
        if isinstance(pattern, PatternCall):
            if isinstance(value, Res):
                return value.kind == pattern.name
            if isinstance(value, Opt):
                # Тот же критерий варианта, что и для PatternName:
                # Some(x) не должен совпадать с значением-None.
                return (value.inner is None) == (pattern.name == "None")
            if isinstance(value, Rec):
                return value.type_name == pattern.name
            if isinstance(value, EnumVal):
                return value.variant == pattern.name
            return False
        return False

    def bind_pattern(self, pattern: Any, value: Any, env: Env) -> None:
        """Связывает имена из шаблона со значениями в окружении."""
        from .ast import PatternName, PatternCall
        if isinstance(pattern, PatternName):
            env.define(pattern.name, value)
        elif isinstance(pattern, PatternCall):
            if isinstance(value, Res) and value.kind == pattern.name:
                if len(pattern.subs) == 1:
                    self.bind_pattern(pattern.subs[0], value.val, env)
            elif isinstance(value, Opt) and pattern.name == "Some":
                if len(pattern.subs) == 1:
                    self.bind_pattern(pattern.subs[0], value.inner, env)
            elif isinstance(value, EnumVal) and value.variant == pattern.name:
                for i, sub in enumerate(pattern.subs):
                    if isinstance(sub, PatternName) and i < len(value.fields):
                        env.define(sub.name, value.fields[i])
            elif isinstance(value, Rec) and value.type_name == pattern.name:
                for i, sub in enumerate(pattern.subs):
                    if isinstance(sub, PatternName) and i < len(value.fields):
                        key = list(value.fields)[i]
                        env.define(sub.name, value.fields[key])


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------
def interpret(module: Module, entry: str = "main", check_contracts: bool = True) -> Any:
    vm = VM(check_contracts=check_contracts)
    return vm.run_module(module, entry)