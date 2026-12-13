"""Верификатор обязательств функций (B13.2/B15/B16, docs/05 §6, слой 3).

Связывает разобранное AST (обязательства `requires` / `ensures`,
инварианты циклов, контракты вызываемых функций, инварианты доменных
типов) с ядром линейной арифметики `axiomc/prover.py`:

* `requires` функции — гипотезы Γ (в пред-состоянии: имена параметров);
* `ensures` — цели G (в пост-состоянии) с подстановкой `result`
  (единственный return тела; иначе обязательство непроверяемо);
* `old(x)` — значение выражения на входе в функцию (для имён,
  переопределённых в теле, пред- и пост-состояния различаются);
* `while ... invariant I` — обязательство сохранности
  I ∧ cond ⇒ I′, где I′ — I с подстановкой выражений тела одного витка;
* вызов `f(a1..ak)` — обязательство `requires(f)[p_i := a_i]` в текущем
  состоянии + факты `ensures(f)` о результате (модульное допущение:
  контракты вызываемых считаются выполненными; итог по модулю —
  конъюнкция по всем функциям);
* `T { f: e }` при `invariant I` у типа `T` — обязательство
  `Γ ⊨ I[f := e]` (статическое доказательство инварианта доменного
  типа на месте конструирования); поле `m.f` (`f: Int`) читается как
  линейная форма, если `m` — известная запись.

Всё, что выходит за разрешимый фрагмент (нелинейность, индексация,
строки, дробные числа, вложенные записи, мутация полей в теле),
верификатор честно объявляет `unknown`: он звукен, но не полон.

API:
    verify_function(module, fn) -> ProofResult
    verify_module(module) -> List[ProofResult]
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .ast import (
    BinOp, UnaryOp, Name, Literal, Paren, Old, Call,
    Let, Assign, Return, If, While, For, ExprStmt,
    FieldAccess, FieldAssign, Index, VecLit, StructLit,
    Function, StructDecl,
)
from .prover import (
    Formula, Lin, cmp_formula, negate, prove, UnsupportedError,
)


# ---------------------------------------------------------------------------
# ProofResult
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProofResult:
    """Результат проверки обязательств одной функции."""

    fn_name: str
    proven: bool
    obligation: str
    span: tuple = ()


# ---------------------------------------------------------------------------
# Значения: линейные формы и записи доменных типов
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Struct:
    """Значение-запись: тип + линейные формы скалярных (Int) полей.

    Нецелые поля (Str и т.п.) в линейный фрагмент не входят и не
    хранятся; доступ к ним — `UnsupportedError` (честный `unknown`).
    """

    name: str
    fields: dict


def _int_field_names(decl) -> List[str]:
    """Имена полей типа `Int` (только они входят в линейный фрагмент)."""
    return [f.name for f in decl.fields
            if getattr(getattr(f, "ty", None), "name", None) == "Int"]


# ---------------------------------------------------------------------------
# Контракты и типы модуля (для вызовов и записей)
# ---------------------------------------------------------------------------

def _assigned_param_names(fn) -> set:
    """Имена параметров, переопределённых в теле функции.

    Учитываются и прямые присваивания, и присваивания полю
    (`obj.field = ...`): запись параметра после вызова может измениться.
    """
    names = set()

    def walk(stmts):
        for st in stmts:
            if isinstance(st, Assign):
                names.add(st.name)
            elif isinstance(st, FieldAssign):
                obj = st.target.obj
                if isinstance(obj, Name):
                    names.add(obj.name)
            elif isinstance(st, If):
                walk(st.then_branch)
                walk(st.else_branch)
            elif isinstance(st, (While, For)):
                walk(st.body)

    walk(fn.body)
    return names & {p.name for p in fn.params}


def _module_contracts(module) -> dict:
    """name -> контракт функции по всем функциям модуля."""
    contracts = {}
    if module is None:
        return contracts
    for decl in module.decls:
        if not isinstance(decl, Function):
            continue
        contracts[decl.name] = {
            "params": [p.name for p in decl.params],
            "param_tys": [getattr(p.ty, "name", None) for p in decl.params],
            "ret_ty": getattr(decl.return_ty, "name", None),
            "requires": list(decl.requires),
            "ensures": list(decl.ensures),
            "reassigned": _assigned_param_names(decl),
        }
    return contracts


def _module_structs(module) -> dict:
    """name -> StructDecl по всем доменным типам модуля."""
    structs = {}
    if module is None:
        return structs
    for decl in module.decls:
        if isinstance(decl, StructDecl):
            structs[decl.name] = decl
    return structs


def _bind_params(fn, structs) -> dict:
    """Пред-состояние: параметры-скаляры — свободные переменные, записи —
    `_Struct` со свободными атомами `name$field` (значения на входе)."""
    env = {}
    for p in fn.params:
        ty = getattr(p.ty, "name", None)
        decl = structs.get(ty)
        if decl is not None:
            env[p.name] = _Struct(
                ty, {f: Lin.var(f"{p.name}${f}") for f in _int_field_names(decl)})
        else:
            env[p.name] = Lin.var(p.name)
    return env


class _CallContext:
    """Состояние модульной проверки: контракты, факты, обязательства."""

    def __init__(self, contracts, structs=None):
        self.contracts = contracts
        self.structs = structs or {}
        self.facts: List[Formula] = []        # накопленные гипотезы
        self.obligations = []                 # (снимок фактов, цель, метка)
        self.fresh = 0
        self.expanding = set()                # защита от рекурсии контрактов

    def fresh_value(self, ty, base: str):
        """Свежее значение объявленного типа `ty` (атомы/поля-атомы)."""
        self.fresh += 1
        n = self.fresh
        decl = self.structs.get(ty)
        if decl is not None:
            return _Struct(ty, {f: Lin.var(f"{base}${f}$c{n}")
                                for f in _int_field_names(decl)})
        return Lin.var(f"{base}$c{n}")


# ---------------------------------------------------------------------------
# Подстановка: AST-выражение -> линейная форма / запись / Formula
# ---------------------------------------------------------------------------

class _Lin:
    """Парсер значений из AST поверх подстановочного окружения.

    `env` — имя -> Lin | _Struct (текущее состояние); `pre` —
    пред-состояние (для `old(...)`); `ctx` — контекст контрактов/типов
    (для вызовов и литералов записей; None — вне фрагмента).
    `lin(...)` требует целое; `value(...)` возвращает и записи.
    """

    def __init__(self, env, pre, ctx=None):
        self.env = env
        self.pre = pre
        self.ctx = ctx

    # --- значения ---------------------------------------------------------

    def lin(self, expr) -> Lin:
        return self._as_lin(self.value(expr), expr)

    @staticmethod
    def _as_lin(v, expr) -> Lin:
        if isinstance(v, Lin):
            return v
        raise UnsupportedError(f"запись не является целым: {expr!r}")

    def value(self, expr):
        kind = type(expr).__name__
        if kind == "Paren":
            return self.value(expr.inner)
        if kind == "Literal":
            v = expr.value
            if isinstance(v, bool) or not isinstance(v, int):
                raise UnsupportedError(f"не линейный литерал: {expr!r}")
            return Lin.const(v)
        if kind == "Name":
            if expr.name not in self.env:
                raise UnsupportedError(f"неизвестное имя: {expr.name!r}")
            val = self.env[expr.name]
            if val is None:
                raise UnsupportedError(
                    f"{expr.name!r}: в теле нет единственного return")
            return val
        if kind == "Old":
            # old(<expr>) — значение выражения на входе в функцию.
            return self._in_pre(expr.inner)
        if kind == "Call":
            return self._call(expr)
        if kind == "FieldAccess":
            return self._field(expr)
        if kind == "StructLit":
            return self._struct_lit(expr)
        if kind == "UnaryOp":
            if expr.op == "-":
                return self._as_lin(self.value(expr.operand),
                                    expr.operand).negated()
            raise UnsupportedError(
                f"не линейная унарная операция: {expr.op!r}")
        if kind == "BinOp":
            left = self._as_lin(self.value(expr.left), expr.left)
            right = self._as_lin(self.value(expr.right), expr.right)
            if expr.op == "+":
                return left.added(right)
            if expr.op == "-":
                return left.subtracted(right)
            if expr.op == "*":
                if left.is_const():
                    return right.scaled(left.const)
                if right.is_const():
                    return left.scaled(right.const)
                raise UnsupportedError(
                    "нелинейное умножение: произведение двух переменных")
            raise UnsupportedError(f"не линейная операция: {expr.op!r}")
        raise UnsupportedError(f"выражение вне фрагмента: {expr!r}")

    # --- спецформы --------------------------------------------------------

    def _in_pre(self, expr):
        saved = self.env
        self.env = self.pre
        try:
            return self.value(expr)
        finally:
            self.env = saved

    def _field(self, expr):
        obj = self.value(expr.obj)
        if not isinstance(obj, _Struct):
            raise UnsupportedError(
                f"поле {expr.field!r} у значения, не являющегося записью")
        if expr.field not in obj.fields:
            raise UnsupportedError(
                f"поле {expr.field!r} вне линейного фрагмента")
        return obj.fields[expr.field]

    def _struct_lit(self, expr):
        """Литерал записи: обязательство инварианта + значение-запись."""
        ctx = self.ctx
        if ctx is None:
            raise UnsupportedError("литерал записи вне контекста типов")
        decl = ctx.structs.get(expr.name)
        if decl is None:
            raise UnsupportedError(f"неизвестный тип записи {expr.name!r}")
        int_names = _int_field_names(decl)
        provided = {}
        for fname, fexpr in expr.fields:
            if fname in int_names:
                provided[fname] = self._as_lin(self.value(fexpr), fexpr)
            else:
                # Нецелевое поле не входит в линейный фрагмент, но вызовы
                # внутри него всё равно должны дать свои обязательства.
                self.register_calls(fexpr)
        fields = {}
        for fname in int_names:
            fields[fname] = provided.get(
                fname, Lin.var(f"{expr.name}${fname}$missing"))
        if decl.invariant is not None:
            # Инвариант типа при конкретных значениях полей: Γ ⊨ I[f := e].
            inv_env = dict(fields)
            goal = _Bool(_Lin(inv_env, inv_env, ctx)).boolean(decl.invariant)
            ctx.obligations.append(
                (list(ctx.facts), goal, f"инвариант типа {expr.name}"))
        return _Struct(expr.name, fields)

    def register_calls(self, expr) -> None:
        """Зарегистрировать обязательства/факты вызовов в выражении."""
        kind = type(expr).__name__
        if kind == "Call":
            self.lin(expr)
        elif kind == "BinOp":
            self.register_calls(expr.left)
            self.register_calls(expr.right)
        elif kind == "UnaryOp":
            self.register_calls(expr.operand)
        elif kind == "Paren":
            self.register_calls(expr.inner)
        elif kind == "Old":
            self.register_calls(expr.inner)
        elif kind == "FieldAccess":
            self.register_calls(expr.obj)
        elif kind == "Index":
            self.register_calls(expr.obj)
            self.register_calls(expr.index)
        elif kind == "VecLit":
            for item in expr.items:
                self.register_calls(item)
        elif kind == "StructLit":
            for _, value in expr.fields:
                self.register_calls(value)

    def _call(self, call):
        """Вызов f(args): обязательство requires + факты ensures."""
        ctx = self.ctx
        if ctx is None:
            raise UnsupportedError("вызов функции вне контекста контрактов")
        if not isinstance(call.callee, Name):
            raise UnsupportedError("вызов не по имени функции")
        name = call.callee.name
        contract = ctx.contracts.get(name)
        if contract is None:
            raise UnsupportedError(
                f"нет контракта вызываемой функции {name!r}")
        if len(call.args) != len(contract["params"]):
            raise UnsupportedError(f"вызов {name}: несовпадение арности")
        arg_vals = [self.value(a) for a in call.args]
        pre_env = dict(zip(contract["params"], arg_vals))
        post_env = {}
        for p, a, pty in zip(contract["params"], arg_vals,
                             contract["param_tys"]):
            post_env[p] = ctx.fresh_value(pty, p) if p in contract["reassigned"] else a
        result_val = ctx.fresh_value(contract["ret_ty"], name)
        post_env["result"] = result_val
        if name in ctx.expanding:
            raise UnsupportedError(
                f"рекурсивный контракт вызова {name!r}")
        ctx.expanding.add(name)
        try:
            # requires — обязательство в текущем состоянии вызывающего.
            req_parser = _Bool(_Lin(pre_env, pre_env, ctx))
            for req in contract["requires"]:
                goal = req_parser.boolean(req)
                ctx.obligations.append(
                    (list(ctx.facts), goal, f"вызов {name}(): requires"))
            # ensures — факты о результате (модульное допущение).
            ens_parser = _Bool(_Lin(post_env, pre_env, ctx))
            for ens in contract["ensures"]:
                ctx.facts.append(ens_parser.boolean(ens))
        finally:
            ctx.expanding.discard(name)
        return result_val


class _Bool:
    """Парсер булевых выражений из AST поверх подстановочного окружения.

    Повторяет `prover.parse_formula`, но атомы строятся через `_Lin`
    с подстановкой; дополнительно поддерживает `old(<expr>)`, поля
    записей и литералы записей.
    """

    def __init__(self, lin: _Lin):
        self.lin = lin

    def boolean(self, expr) -> Formula:
        kind = type(expr).__name__
        if kind == "Paren":
            return self.boolean(expr.inner)
        if kind == "Literal":
            if isinstance(expr.value, bool):
                return Formula("true" if expr.value else "false")
            raise UnsupportedError(f"не булевый литерал: {expr!r}")
        if kind == "UnaryOp":
            if expr.op in ("!", "not"):
                return negate(self.boolean(expr.operand))
            raise UnsupportedError(
                f"не булевая унарная операция: {expr.op!r}")
        if kind == "BinOp":
            op = expr.op
            if op in ("and", "or"):
                return Formula(op, [self.boolean(expr.left),
                                    self.boolean(expr.right)])
            if op in ("==", "!=", "<", "<=", ">", ">="):
                return cmp_formula(op, self.lin.lin(expr.left),
                                   self.lin.lin(expr.right))
            raise UnsupportedError(f"не булева операция: {op!r}")
        raise UnsupportedError(f"выражение вне булева фрагмента: {expr!r}")


def _subst_formula(f: Formula, env) -> Formula:
    """Подстановка выражений из env в атомы формулы."""
    if f.tag == "cmp":
        return cmp_formula(f.op, _subst_lin(f.left, env),
                           _subst_lin(f.right, env))
    if f.tag in ("and", "or"):
        return Formula(f.tag, [_subst_formula(a, env) for a in f.args])
    if f.tag == "not":
        return Formula("not", [_subst_formula(f.args[0], env)])
    return f


def _subst_lin(l: Lin, env) -> Lin:
    """Заменяет в Lin переменные на их значения из env (только Lin)."""
    out = Lin.zero()
    for v, c in l.coeffs:
        if v in env:
            out = out.added(env[v].scaled(c))
        else:
            out = out.added(Lin.var(v).scaled(c))
    return out.added(Lin.const(l.const))


# ---------------------------------------------------------------------------
# Обход тела функции
# ---------------------------------------------------------------------------

class _BodyWalker:
    """Сбор обязательств тела: пост-состояние, инварианты, вызовы, return.

    Ведёт пост-состояние `post` (имя -> Lin | _Struct); в `while`
    фиксирует invariant/cond и делает переменные, присвоенные в теле,
    непрозрачными после цикла (значение после n итераций линейно не
    выражается — это и есть работа инварианта). Записи в состоянии
    цикла — вне фрагмента.
    """

    def __init__(self, params, ctx):
        self.params = dict(params)   # пред-состояние (для old(...))
        self.post = dict(params)     # имя -> Lin | _Struct (пост-состояние)
        self.ctx = ctx
        self.invariants = []         # dict-и инвариантов циклов
        self.ret = None              # значение единственного return или None

    # --- обход statements -------------------------------------------------

    def walk(self, stmts, in_loop: bool = False) -> None:
        for st in stmts:
            if isinstance(st, Let):
                self.post[st.name] = self._value(st.value)
            elif isinstance(st, Assign):
                self.post[st.name] = self._value(st.value)
            elif isinstance(st, Return):
                if in_loop:
                    raise UnsupportedError(
                        "return внутри цикла не верифицируется")
                if self.ret is not None:
                    raise UnsupportedError(
                        "несколько точек возврата не верифицируются")
                if st.value is not None:
                    self.ret = self._value(st.value)
            elif isinstance(st, While):
                self._walk_while(st)
            elif isinstance(st, If):
                raise UnsupportedError("ветвления не верифицируются")
            elif isinstance(st, For):
                raise UnsupportedError("for не верифицируется")
            elif isinstance(st, FieldAssign):
                raise UnsupportedError(
                    "присваивание полю в теле не верифицируется")
            elif isinstance(st, ExprStmt):
                # Выражение-statement: на линейное состояние не влияет,
                # но обязательства вызовов внутри него — влияют.
                self._walk_calls(st.expr)
            else:
                raise UnsupportedError(
                    f"конструкция не верифицируется: {type(st).__name__}")

    def _walk_calls(self, expr) -> None:
        """Найти и проверить вызовы внутри statement-выражения."""
        _Lin(self.post, self.params, self.ctx).register_calls(expr)

    def _walk_while(self, st) -> None:
        if st.invariant is None:
            raise UnsupportedError("цикл без инварианта не верифицируется")
        entry_env = dict(self.post)
        if any(isinstance(v, _Struct) for v in entry_env.values()):
            raise UnsupportedError(
                "запись в состоянии цикла не верифицируется")
        # Символьное окружение: каждое имя — свободная переменная.
        # Инвариант — предикат над именами: сохранность доказывается
        # для произвольного состояния, удовлетворяющего I.
        sym_env = {name: Lin.var(name) for name in entry_env}
        cond = self._boolean(st.cond, sym_env)
        inv = self._boolean(st.invariant, sym_env)
        # Один виток от произвольного состояния, удовлетворяющего I;
        # I ∧ cond — локальные факты на время обхода тела.
        step_env = dict(sym_env)
        assigned = set()
        declared = {}
        saved = len(self.ctx.facts)
        self.ctx.facts.extend([inv, cond])
        try:
            self._track_assignments(st.body, step_env, assigned, declared)
        finally:
            del self.ctx.facts[saved:saved + 2]
        # I′ — формула инварианта с подстановкой выражений step_env.
        inv_post = _subst_formula(inv, step_env)
        # После цикла: присвоенные имена становятся непрозрачными.
        # Имена уникальны для каждого цикла: иначе инварианты разных
        # циклов склеились бы на одном атоме (незвучно).
        tag = len(self.invariants)
        for name in assigned:
            self.post[name] = Lin.var(f"{name}$opaque{tag}")
        for name, val in step_env.items():
            if name not in assigned and name not in declared:
                self.post[name] = val
        # Переменные, объявленные в теле цикла, наружу не выходят.
        for name, prev in declared.items():
            if prev is None:
                self.post.pop(name, None)
            else:
                self.post[name] = prev
        # Факт на выходе цикла — I в состоянии непосредственно после
        # цикла (не в финальном состоянии функции!).
        exit_form = _subst_formula(inv, self.post)
        self.invariants.append({
            "inv": inv,
            "cond": cond,
            "entry_env": entry_env,
            "inv_post": inv_post,
            "exit_form": exit_form,
        })

    def _track_assignments(self, stmts, env, assigned, declared) -> None:
        """Присвоения в env; If/For/вложенный While/Return — ошибка."""
        for st in stmts:
            if isinstance(st, Let):
                if st.name not in declared:
                    declared[st.name] = env.get(st.name)
                env[st.name] = self._scalar_in(st.value, env)
            elif isinstance(st, Assign):
                assigned.add(st.name)
                env[st.name] = self._scalar_in(st.value, env)
            elif isinstance(st, While):
                raise UnsupportedError("вложенные циклы не верифицируются")
            elif isinstance(st, If):
                raise UnsupportedError("ветвления не верифицируются")
            elif isinstance(st, For):
                raise UnsupportedError("for не верифицируется")
            elif isinstance(st, Return):
                raise UnsupportedError(
                    "return внутри цикла не верифицируется")
            elif isinstance(st, FieldAssign):
                raise UnsupportedError(
                    "присваивание полю в цикле не верифицируется")
            elif isinstance(st, ExprStmt):
                self._walk_calls(st.expr)
            else:
                raise UnsupportedError(
                    f"конструкция не верифицируется: {type(st).__name__}")

    # --- формулы ----------------------------------------------------------

    def _value(self, expr):
        return _Lin(self.post, self.params, self.ctx).value(expr)

    def _scalar_in(self, expr, env) -> Lin:
        """Значение в env, обязанное быть линейным (состояние цикла)."""
        val = _Lin(env, self.params, self.ctx).value(expr)
        if isinstance(val, _Struct):
            raise UnsupportedError("запись в цикле не верифицируется")
        return val

    def _boolean(self, expr, env) -> Formula:
        return _Bool(_Lin(env, self.params, self.ctx)).boolean(expr)


# ---------------------------------------------------------------------------
# Публичный API
# ---------------------------------------------------------------------------

def obligation_of(fn, module=None) -> dict:
    """Разобрать обязательства функции `fn` (с контрактами модуля).

    Возвращает dict:
        `hyps` — List[Formula] (requires, пред-состояние);
        `walker` — _BodyWalker (пост-состояние, инварианты, return);
        `ctx` — _CallContext (факты и обязательства вызовов).

    Бросает `UnsupportedError`, если что-то вне разрешимого фрагмента.
    """
    contracts = _module_contracts(module)
    structs = _module_structs(module)
    params = _bind_params(fn, structs)
    # Вызовы в requires самой функции — вне фрагмента (пустые контракты),
    # но типы записей для доступа к полям доступны.
    req_ctx = _CallContext({}, structs)
    hyps = [_Bool(_Lin(params, params, req_ctx)).boolean(e)
            for e in fn.requires]
    # Инварианты типов параметров: корректное значение записи им
    # удовлетворяет. Нелинейный инвариант пропускаем (неполнота, не звук).
    for p in fn.params:
        decl = structs.get(getattr(p.ty, "name", None))
        if decl is None or decl.invariant is None:
            continue
        env = params[p.name].fields
        try:
            hyps.append(_Bool(_Lin(env, env, req_ctx)).boolean(decl.invariant))
        except UnsupportedError:
            continue
    ctx = _CallContext(contracts, structs)
    ctx.facts = list(hyps)
    walker = _BodyWalker(params, ctx)
    walker.walk(fn.body)
    return {"hyps": hyps, "walker": walker, "fn": fn, "ctx": ctx}


def verify_function(module, fn) -> ProofResult:
    """Проверить обязательства `requires` / `ensures` функции `fn`.

    Возвращает `ProofResult`; при недоказуемости или выходе за
    разрешимый фрагмент — `proven=False` с честной причиной.
    """
    name = getattr(fn, "name", "?")
    span = tuple(getattr(fn, "span", ()) or ())
    try:
        obl = obligation_of(fn, module)
        walker = obl["walker"]
        ctx = obl["ctx"]
        facts = ctx.facts  # живой список: вызовы добавляют факты
        # Инварианты циклов: инициализация (при известных значениях
        # входа) + сохранность для произвольного состояния, где I верен.
        for inv in walker.invariants:
            entry = _subst_formula(inv["inv"], inv["entry_env"])
            if not prove(facts, entry):
                return ProofResult(
                    name, False, "инициализация инварианта не доказана", span)
            if not prove(facts + [inv["inv"], inv["cond"]], inv["inv_post"]):
                return ProofResult(
                    name, False, "сохранность инварианта не доказана", span)
            facts.append(inv["exit_form"])
        # Цели: ensures в пост-состоянии (+ вызовы внутри ensures).
        post_env = dict(walker.post)
        post_env["result"] = walker.ret  # None, если return-выражения нет
        goals = [_Bool(_Lin(post_env, walker.params, ctx)).boolean(e)
                 for e in obl["fn"].ensures]
        # Обязательства вызовов и конструкторов: цели из снимков фактов.
        for snapshot, goal, label in ctx.obligations:
            if not prove(snapshot, goal):
                return ProofResult(name, False,
                                   f"{label} не доказано", span)
        for g in goals:
            if not prove(facts, g):
                return ProofResult(name, False,
                                   "обязательство ensures не доказано", span)
    except UnsupportedError as e:
        return ProofResult(name, False,
                           f"вне разрешимого фрагмента: {e}", span)
    return ProofResult(name, True, "requires => ensures", span)


def verify_module(module) -> List[ProofResult]:
    """Проверить обязательства всех функций модуля."""
    results = []
    for decl in module.decls:
        if isinstance(decl, Function):
            results.append(verify_function(module, decl))
    return results
