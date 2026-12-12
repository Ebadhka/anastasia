"""Статический тайп-чекер ядра языка Axiom.

Однопроходная проверка AST, построенной парсером:
  • типы выражений;
  • совместимость объявлений let/var и присваиваний;
  • типы возврата функций;
  • аргументы и арность вызовов функций;
  • минимальная система эффектов: функция, объявленная `effects: Pure`,
    не может вызывать функции с не-Pure эффектами.

Результат — список Diagnostic (строка, столбец, сообщение).
Чекер не бросает исключений: все ошибки накапливаются.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .ast import (
    Module, Function, Let, Assign, Return, If, For, While,
    ExprStmt, BinOp, UnaryOp, Range, Literal, Name, Call, FieldAccess,
    MatchExpr, Paren, TypeRef, PatternName, PatternCall, Index, VecLit,
)

# ---------------------------------------------------------------------------
# Вспомогательные типы
# ---------------------------------------------------------------------------

#: Базовые числовые типы (Int, Decimal).
NUMERIC_TYPES = {"Int", "Decimal"}

#: Имена типов, которым чекер знает операции.
BASE_TYPE_NAMES = NUMERIC_TYPES | {"Bool", "Char", "Str", "Unit",
                                   "Vec", "Option", "Result"}

class TypeUnion:
    """Объединение имён базовых типов в сигнатуре встроенной функции.

    Нужен там, где рантайм не различает типы (Char и Str — оба Python-str),
    но статическая проверка должна принять любое из имён.
    """

    __slots__ = ("names",)

    def __init__(self, *names: str) -> None:
        self.names = names

    def __str__(self) -> str:
        return " | ".join(self.names)


#: Встроенные функции уровня ядра: имя -> (типы параметров, тип возврата).
#: Отражает BUILTINS в vm.py.
BUILTIN_SIGNATURES = {
    "ord": ([TypeUnion("Char", "Str")], TypeRef("Int")),
    "chr": ([TypeRef("Int")], TypeRef("Char")),
    "char_at": ([TypeRef("Str"), TypeRef("Int")], TypeRef("Str")),
}


def type_eq(a: Optional[TypeRef], b: Optional[TypeRef]) -> bool:
    """Структурное равенство типов.

    None (неизвестный тип) совместим со всем — так доменные типы
    (Money, Address и т.п.) не ломают проверку до появления
    деклараций типов.
    """
    if a is None or b is None:
        return True
    if a.name != b.name:
        return False
    # Пустой вектор `[]` (без указания типа элемента) совместим с любым
    # `Vec<T>`: тип элемента выводится из контекста присваивания.
    if a.name == "Vec" and (not a.args or not b.args):
        return True
    if len(a.args) != len(b.args):
        return False
    return all(type_eq(x, y) for x, y in zip(a.args, b.args))


def literal_type(value) -> TypeRef:
    """Тип Python-значения → тип Axiom."""
    if isinstance(value, bool):
        return TypeRef("Bool")
    if isinstance(value, int):
        return TypeRef("Int")
    if isinstance(value, float):
        return TypeRef("Decimal")
    if isinstance(value, str):
        return TypeRef("Str")
    raise TypeError(f"неизвестный литерал: {value!r}")


def fmt_type(t: Optional[TypeRef]) -> str:
    return str(t) if t is not None else "?"


# ---------------------------------------------------------------------------
# Диагностика
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Diagnostic:
    line: int
    col: int
    message: str

    def format(self) -> str:
        return f"{self.line}:{self.col}: {self.message}"


# ---------------------------------------------------------------------------
# Чекер
# ---------------------------------------------------------------------------

class Typer:
    """Проверяет модуль; ошибки копятся в `diagnostics`.

    Побочный эффект: каждый узел выражения получает аннотацию типа
    (`expr.ty`), которую потребляют кодогенератор и другие потребители AST.
    """

    def __init__(self) -> None:
        self.diagnostics: List[Diagnostic] = []
        # Имя функции → её объявление (для проверки вызовов).
        self.functions: dict = {}
        # Имя функции → нормализованный эффект ("pure"/"io"/...).
        self.effects: dict = {}
        # Эффект текущей проверяемой функции (None — вне функции).
        self.current_effect: Optional[str] = None
        # Объявленный тип возврата текущей функции (None — без `->`).
        self.current_return_ty: Optional[TypeRef] = None

    # -- внешний интерфейс --------------------------------------------------

    def check_module(self, module: Module) -> List[Diagnostic]:
        # Проход 1: собираем сигнатуры функций.
        for decl in module.decls:
            if isinstance(decl, Function):
                if decl.name in self.functions:
                    self._error(decl.span,
                                f"функция '{decl.name}' уже определена")
                self.functions[decl.name] = decl
                self.effects[decl.name] = self._norm_effect(decl.effects)
        # Проход 2: проверяем тела.
        for decl in module.decls:
            if isinstance(decl, Function):
                self.current_effect = self._norm_effect(decl.effects)
                self._check_function(decl)
                self.current_effect = None
                self.current_return_ty = None
        return self.diagnostics

    # -- функции -------------------------------------------------------------

    def _norm_effect(self, eff: Optional[str]) -> str:
        return (eff or "pure").strip().lower()

    def _check_function(self, fn: Function) -> None:
        env: Dict[str, TypeRef] = {p.name: p.ty for p in fn.params}
        self.current_return_ty = fn.return_ty
        # Предикаты require/ensure проверяем как выражения: в окружении
        # параметры + `result` (тип неизвестен).
        pred_env = dict(env, result=None)
        for pred in list(fn.requires) + list(fn.ensures):
            self._check_expr(pred, pred_env)
        for stmt in fn.body:
            self._check_stmt(stmt, env)

    # -- statements ----------------------------------------------------------

    def _check_stmt(self, stmt, env: Dict[str, TypeRef]) -> None:
        if isinstance(stmt, Let):
            val_t = self._check_expr(stmt.value, env)
            if not type_eq(val_t, stmt.ty):
                self._error(stmt.span,
                            f"привязка '{stmt.name}': "
                            f"{fmt_type(val_t)} не присваивается к {stmt.ty}")
            env[stmt.name] = stmt.ty
        elif isinstance(stmt, Assign):
            val_t = self._check_expr(stmt.value, env)
            if stmt.name not in env:
                self._error(stmt.span,
                            f"присваивание неизвестному имени '{stmt.name}'")
            elif not type_eq(val_t, env[stmt.name]):
                self._error(stmt.span,
                            f"присваивание '{stmt.name}': "
                            f"{fmt_type(val_t)} не присваивается к "
                            f"{fmt_type(env[stmt.name])}")
        elif isinstance(stmt, Return):
            if stmt.value is not None:
                val_t = self._check_expr(stmt.value, env)
                if not type_eq(val_t, self.current_return_ty):
                    self._error(
                        stmt.span,
                        f"return: {fmt_type(val_t)} не присваивается к "
                        f"{fmt_type(self.current_return_ty)}",
                    )
            elif self.current_return_ty is not None:
                self._error(
                    stmt.span,
                    "return без значения в функции, объявленной "
                    f"-> {fmt_type(self.current_return_ty)}",
                )
        elif isinstance(stmt, If):
            self._check_bool(self._check_expr(stmt.cond, env),
                             stmt.span, "условие if")
            for s in stmt.then_branch:
                self._check_stmt(s, env)
            for s in stmt.else_branch:
                self._check_stmt(s, env)
        elif isinstance(stmt, For):
            it = self._check_expr(stmt.iterable, env)
            body_env = dict(env)
            var_ty = stmt.var_ty
            # Вывод типа итератора: `for x in v` без аннотации при
            # v: Vec<T> даёт x: T — иначе тип элемента теряется и
            # конкатенация/присваивания дальше не проверяются.
            if var_ty is None and it is not None \
                    and it.name == "Vec" and it.args:
                var_ty = it.args[0]
            body_env[stmt.var] = var_ty
            for s in stmt.body:
                self._check_stmt(s, body_env)
        elif isinstance(stmt, While):
            self._check_bool(self._check_expr(stmt.cond, env),
                             stmt.span, "условие while")
            if stmt.invariant is not None:
                self._check_bool(self._check_expr(stmt.invariant, env),
                                 stmt.span, "invariant")
            for s in stmt.body:
                self._check_stmt(s, env)
        elif isinstance(stmt, ExprStmt):
            self._check_expr(stmt.expr, env)
        # Неизвестные узлы парсер не порождает — пропускаем.

    # -- expressions ---------------------------------------------------------

    def _check_expr(self, expr, env: Dict[str, TypeRef]) -> Optional[TypeRef]:
        """Проверить выражение; аннотировать тип узла (expr.ty) и вернуть его."""
        t = self._check_expr_type(expr, env)
        expr.ty = t
        return t

    def _check_expr_type(self, expr, env: Dict[str, TypeRef]) -> Optional[TypeRef]:
        if isinstance(expr, Literal):
            return literal_type(expr.value)
        if isinstance(expr, VecLit):
            # Пустой вектор — тип неизвестен (выведется из контекста).
            if not expr.items:
                return TypeRef("Vec")
            elem = self._check_expr(expr.items[0], env)
            # Вектор гомогенный: остальные элементы обязаны совпадать
            # с типом первого.
            for other in expr.items[1:]:
                ot = self._check_expr(other, env)
                if elem is not None and ot is not None and not type_eq(elem, ot):
                    self._error(
                        expr.span,
                        f"векторный литерал: элемент типа {fmt_type(ot)} "
                        f"не согласуется с типом {fmt_type(elem)}",
                    )
            return TypeRef("Vec", [elem]) if elem is not None else TypeRef("Vec")
        if isinstance(expr, Name):
            if expr.name not in env:
                self._error(expr.span, f"неизвестное имя '{expr.name}'")
                return None
            return env[expr.name]
        if isinstance(expr, Paren):
            return self._check_expr(expr.inner, env)
        if isinstance(expr, Range):
            st = self._check_expr(expr.start, env)
            et = self._check_expr(expr.end, env)
            self._check_int(st, expr.start.span, "начало диапазона")
            self._check_int(et, expr.end.span, "конец диапазона")
            # Тип элемента диапазона — Int; сам Range как тип пока не
            # моделируется, чекер минимальный и этого достаточно.
            return TypeRef("Int")
        if isinstance(expr, BinOp):
            lt = self._check_expr(expr.left, env)
            rt = self._check_expr(expr.right, env)
            return self._check_binop(expr, lt, rt)
        if isinstance(expr, UnaryOp):
            ot = self._check_expr(expr.operand, env)
            self._check_unary(expr, ot)
            return ot
        if isinstance(expr, Call):
            return self._check_call(expr, env)
        if isinstance(expr, FieldAccess):
            self._check_expr(expr.obj, env)
            return None
        if isinstance(expr, Index):
            ot = self._check_expr(expr.obj, env)
            it = self._check_expr(expr.index, env)
            # Индекс обязан быть Int — навязываем это контейнерам,
            # семантику которых чекер знает (Str, Vec); неизвестным
            # доменным типам не ограничиваем.
            if ot is not None and ot.name in ("Str", "Vec"):
                self._check_int(it, expr.index.span, "индекс")
            # Тип элемента выводится из контейнера.
            if ot is not None and ot.name == "Str":
                return TypeRef("Char")
            if ot is not None and ot.name == "Vec" and ot.args:
                return ot.args[0]
            return None
        if isinstance(expr, MatchExpr):
            self._check_expr(expr.subject, env)
            for pattern, body in expr.arms:
                arm_env = dict(env)
                self._bind_pattern(pattern, arm_env)
                self._check_expr(body, arm_env)
            return None
        return None

    def _check_binop(self, expr, lt, rt) -> Optional[TypeRef]:
        op = expr.op
        span = expr.span
        if op in ("and", "or", "&&", "||"):
            self._check_bool(lt, span, f"операнд '{op}' (левый)")
            self._check_bool(rt, span, f"операнд '{op}' (правый)")
            return TypeRef("Bool")
        if op in ("==", "!="):
            if lt is not None and rt is not None and not type_eq(lt, rt):
                self._error(span, f"сравнение {fmt_type(lt)} и {fmt_type(rt)}")
            return TypeRef("Bool")
        if op in ("<", "<=", ">", ">="):
            self._check_number(lt, span, f"операнд '{op}' (левый)")
            self._check_number(rt, span, f"операнд '{op}' (правый)")
            return TypeRef("Bool")
        if op == "+":
            # Смешивать числа и строки нельзя — неявного приведения нет
            # (спецификация: "1" не Int). Либо обе операнды — Str
            # (конкатенация), либо оба — числа. Char участвует в
            # конкатенации как односимвольная строка: допустимо, когда
            # хотя бы один операнд — Str (Char + Char отклоняется —
            # результат двухсимвольный и требует явного преобразования).
            if lt is not None and rt is not None:
                str_char = {"Str", "Char"}
                if lt.name == "Char" and rt.name == "Char":
                    self._error(
                        span,
                        "операнд '+': Char + Char даёт двухсимвольную "
                        "строку; нужно явное преобразование")
                    return TypeRef("Str")
                if (lt.name in str_char and rt.name in str_char
                        and (lt.name == "Str" or rt.name == "Str")):
                    return TypeRef("Str")
                self._check_number(lt, span, "операнд '+' (левый)")
                self._check_number(rt, span, "операнд '+' (правый)")
                return self._numeric_result(lt, rt)
            return None
        if op in ("-", "*", "/"):
            self._check_number(lt, span, f"операнд '{op}' (левый)")
            self._check_number(rt, span, f"операнд '{op}' (правый)")
            if op == "/":
                return TypeRef("Decimal")
            return self._numeric_result(lt, rt)
        if op == "%":
            self._check_number(lt, span, "операнд '%' (левый)")
            self._check_number(rt, span, "операнд '%' (правый)")
            return self._numeric_result(lt, rt)
        return None

    def _check_unary(self, expr, ot) -> None:
        if expr.op == "-":
            self._check_number(ot, expr.span, "операнд унарного '-'")
        elif expr.op == "!":
            self._check_bool(ot, expr.span, "операнд унарного '!'")

    def _check_call(self, expr, env: Dict[str, TypeRef]) -> Optional[TypeRef]:
        """Проверить вызов; вернуть тип результата (или None, если не выводим).

        Для встроенных функций (ord/chr) тип возврата выводится; для
        пользовательских и неизвестных — как раньше, None.
        """
        callee = expr.callee
        # Встроенные функции уровня ядра: типизированы, effects-проверка
        # не нужна (чистые).
        if isinstance(callee, Name) and callee.name in BUILTIN_SIGNATURES:
            param_tys, ret_ty = BUILTIN_SIGNATURES[callee.name]
            if len(expr.args) != len(param_tys):
                self._error(expr.span,
                            f"функция '{callee.name}': аргументов "
                            f"{len(param_tys)}, получено {len(expr.args)}")
            else:
                for arg, pty in zip(expr.args, param_tys):
                    at = self._check_expr(arg, env)
                    if not self._builtin_arg_ok(pty, at):
                        self._error(arg.span,
                                    f"аргумент функции '{callee.name}': "
                                    f"{fmt_type(at)} не соответствует "
                                    f"{fmt_type(pty)}")
            return ret_ty
        # Аргументы проверяются один раз: в цикле по параметрам (известная
        # функция) либо отдельно (неизвестная функция / не-имя в callee).
        if isinstance(callee, Name):
            if callee.name not in self.functions:
                self._error(callee.span,
                            f"вызов неизвестной функции '{callee.name}'")
                for a in expr.args:
                    self._check_expr(a, env)
                return
            fn = self.functions[callee.name]
            if len(expr.args) != len(fn.params):
                self._error(expr.span,
                            f"функция '{fn.name}': аргументов "
                            f"{len(fn.params)}, получено {len(expr.args)}")
                for a in expr.args:
                    self._check_expr(a, env)
                return
            for arg, param in zip(expr.args, fn.params):
                at = self._check_expr(arg, env)
                if not type_eq(at, param.ty):
                    self._error(arg.span,
                                f"аргумент '{param.name}' функции "
                                f"'{fn.name}': {fmt_type(at)} не "
                                f"соответствует {param.ty}")
            # Система эффектов: Pure не вызывает не-Pure.
            if self.current_effect == "pure":
                callee_eff = self.effects.get(fn.name, "pure")
                if callee_eff != "pure":
                    self._error(expr.span,
                                f"чистая функция вызывает '{fn.name}' "
                                f"с эффектом {callee_eff}")
        else:
            self._check_expr(callee, env)
            for a in expr.args:
                self._check_expr(a, env)

    @staticmethod
    def _builtin_arg_ok(pty, at: Optional[TypeRef]) -> bool:
        """Сравнить тип аргумента встроенной функции с объявленным.

        Поддерживает объединение типов (TypeUnion): аргумент принимает
        любое из перечисленных имён.
        """
        if isinstance(pty, TypeUnion):
            return at is not None and at.name in pty.names
        return type_eq(at, pty)

    def _bind_pattern(self, pattern, env: Dict[str, TypeRef]) -> None:
        """Связывает имена шаблона match-выражения в окружение."""
        if isinstance(pattern, PatternName):
            env.setdefault(pattern.name, None)
        elif isinstance(pattern, PatternCall):
            for sub in pattern.subs:
                self._bind_pattern(sub, env)

    # -- утилиты -------------------------------------------------------------

    def _check_bool(self, t: Optional[TypeRef], span, what: str) -> None:
        if t is not None and t.name != "Bool":
            self._error(span, f"{what}: ожидался Bool, получен {fmt_type(t)}")

    def _check_number(self, t: Optional[TypeRef], span, what: str) -> None:
        if t is not None and t.name not in NUMERIC_TYPES:
            self._error(span, f"{what}: ожидалось число, получен {fmt_type(t)}")

    def _check_int(self, t: Optional[TypeRef], span, what: str) -> None:
        if t is not None and t.name != "Int":
            self._error(span, f"{what}: ожидался Int, получен {fmt_type(t)}")

    def _error(self, span, message: str) -> None:
        line, col = span if span else (0, 0)
        self.diagnostics.append(Diagnostic(line, col, message))

    def _numeric_result(self, lt, rt) -> TypeRef:
        if lt is not None and lt.name == "Decimal":
            return TypeRef("Decimal")
        if rt is not None and rt.name == "Decimal":
            return TypeRef("Decimal")
        return TypeRef("Int")


def check_module(module: Module) -> List[Diagnostic]:
    """Удобная обёртка: проверить модуль и вернуть diagnostics."""
    return Typer().check_module(module)
