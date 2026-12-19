"""Верификатор обязательств функций (B13.2/B15/B16, docs/05 §6, слой 3).

Связывает разобранное AST (обязательства `requires` / `ensures`,
инварианты циклов, контракты вызываемых функций, инварианты доменных
типов) с ядром линейной арифметики `anastasia/prover.py`:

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
  линейная форма, если `m` — известная запись;
* `m.f = e` — обновление пост-состояния записи и обязательство
  повторной проверки инварианта `Γ ⊨ I[f := e]`; при алиасинге записи
  и после вызова, который мог её изменить, — честный `unknown`;
* `n / k`, `n % k` при целом ненулевом `k` — свежий атом частного и
  точная для целых аксиома усечения к нулю (ослабление до ℚ сохраняет
  звукность).

Всё, что выходит за разрешимый фрагмент (нелинейность, индексация,
строки, дробные числа, вложенные записи, алиасинг при мутации, деление
в цикле), верификатор честно объявляет `unknown`: он звукен, но не полон.

API:
    verify_function(module, fn) -> ProofResult
    verify_module(module) -> List[ProofResult]
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import count, permutations
from typing import List

from .ast import (
    BinOp, UnaryOp, Name, Literal, Paren, Old, Call,
    Let, Assign, Return, If, While, For, ExprStmt, Range,
    FieldAccess, FieldAssign, Index, VecLit, StructLit,
    Function, StructDecl, EnumDecl, MatchExpr, PatternName, PatternCall,
    Lambda,
)
from .prover import (
    Formula, Lin, cmp_formula, negate, prove, UnsupportedError,
)


# ---------------------------------------------------------------------------
# ProofResult и VerificationError
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProofResult:
    """Результат проверки обязательств одной функции."""

    fn_name: str
    proven: bool
    obligation: str
    span: tuple = ()


@dataclass(frozen=True)
class VerificationError:
    """Структурированная ошибка верификации для ИИ-потребителей.
    
    Содержит не только сообщение, но и контекст:
    - что именно не доказано
    - почему это не доказано
    - как это исправить
    """
    
    fn_name: str
    error_type: str  # "recursion", "nonlinear", "division", "unproven", "invariant"
    message: str
    context: dict = None  # {"call": "fact(n-1)", "suggested_measure": "n", ...}
    suggestion: str = None  # "добавь measure: n"
    
    def format(self) -> str:
        """Форматировать ошибку для вывода пользователю."""
        lines = [f"{self.fn_name}: {self.message}"]
        if self.context:
            for key, value in self.context.items():
                lines.append(f"  {key}: {value}")
        if self.suggestion:
            lines.append(f"  решение: {self.suggestion}")
        return "\n".join(lines)
    
    @classmethod
    def recursion_without_measure(cls, fn_name: str, call_site: str, 
                                   suggested_measure: str = None) -> "VerificationError":
        """Ошибка: рекурсия без measure."""
        context = {"найдено": call_site}
        if suggested_measure:
            context["предложено"] = f"measure: {suggested_measure}"
        return cls(
            fn_name=fn_name,
            error_type="recursion",
            message="рекурсивная функция требует индукции",
            context=context,
            suggestion=f"добавь `measure: {suggested_measure}` или используй автоматический вывод"
                       if suggested_measure else "добавь аннотацию measure"
        )
    
    @classmethod
    def nonlinear_operation(cls, fn_name: str, expression: str,
                            operation: str = "нелинейное умножение") -> "VerificationError":
        """Ошибка: нелинейная операция вне разрешимого фрагмента."""
        return cls(
            fn_name=fn_name,
            error_type="nonlinear",
            message=f"обязательство ensures не доказано: {operation}",
            context={"выражение": expression},
            suggestion="верификатор поддерживает только линейную арифметику; "
                       "для нелинейных случаев добавь аннотацию или используй внешний верификатор"
        )
    
    @classmethod
    def division_by_variable(cls, fn_name: str, divisor: str) -> "VerificationError":
        """Ошибка: деление на переменную без гарантии ненулевости."""
        return cls(
            fn_name=fn_name,
            error_type="division",
            message="деление на переменную без гарантии ненулевости",
            context={"делитель": divisor},
            suggestion=f"добавь предусловие `requires: {divisor} != 0`"
        )


    @classmethod
    def unproven_obligation(cls, fn_name: str, obligation: str,
                           attempted_proof: str = None) -> "VerificationError":
        """Ошибка: обязательство не доказано."""
        context = {"цель": obligation}
        if attempted_proof:
            context["попытка доказательства"] = attempted_proof
        return cls(
            fn_name=fn_name,
            error_type="unproven",
            message="обязательство ensures не доказано",
            context=context,
            suggestion="проверьте логику функции или добавьте аннотацию для верификатора"
        )


# ---------------------------------------------------------------------------
# Значения: линейные формы и записи доменных типов
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Struct:
    """Значение-запись: тип + линейные формы скалярных (Int) полей.

    Нецелые поля (Str и т.п.) в линейный фрагмент не входят и не
    хранятся; доступ к ним — `UnsupportedError` (честный `unknown`).
    `ref` — идентичность записи: имена с общим `ref` ссылаются на один
    объект (ссылочная семантика VM), поэтому мутация при алиасинге
    недоказуема.
    """

    name: str
    fields: dict
    ref: int = 0


@dataclass(frozen=True)
class _Vec:
    """Значение-вектор: длина (линейная форма) + атом-идентичность.

    Элементы хранятся лениво: индексация `xs[i]` порождает свежий атом
    `elem$<ref>$<i>` при доказуемо корректном индексе (`0 <= i < len`),
    иначе — честный `unknown`. `ref` — идентичность: имена с общим
    `ref` ссылаются на один объект, поэтому мутация (`push`) при
    алиасинге недоказуема.
    """

    length: object
    ref: int = 0


_ref_counter = count(1)


def _next_ref() -> int:
    return next(_ref_counter)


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


def _iter_stmt_nodes(stmts):
    """Все statements функции, включая вложенные тела."""
    for st in stmts:
        yield st
        if isinstance(st, If):
            yield from _iter_stmt_nodes(st.then_branch)
            yield from _iter_stmt_nodes(st.else_branch)
        elif isinstance(st, (While, For)):
            yield from _iter_stmt_nodes(st.body)


def _iter_calls_expr(expr):
    """Все вызовы в выражении: [(имя_функции, [аргументы])]."""
    if expr is None:
        return
    kind = type(expr).__name__
    if kind == "Call":
        if isinstance(expr.callee, Name):
            yield (expr.callee.name, list(expr.args))
        for a in expr.args:
            yield from _iter_calls_expr(a)
        if not isinstance(expr.callee, Name):
            yield from _iter_calls_expr(expr.callee)
    elif kind == "Paren":
        yield from _iter_calls_expr(expr.inner)
    elif kind == "Old":
        yield from _iter_calls_expr(expr.inner)
    elif kind == "UnaryOp":
        yield from _iter_calls_expr(expr.operand)
    elif kind == "BinOp":
        yield from _iter_calls_expr(expr.left)
        yield from _iter_calls_expr(expr.right)
    elif kind == "FieldAccess":
        yield from _iter_calls_expr(expr.obj)
    elif kind == "Index":
        yield from _iter_calls_expr(expr.obj)
        yield from _iter_calls_expr(expr.index)
    elif kind == "VecLit":
        for item in expr.items:
            yield from _iter_calls_expr(item)
    elif kind == "StructLit":
        for _, value in expr.fields:
            yield from _iter_calls_expr(value)
    elif kind == "MatchExpr":
        yield from _iter_calls_expr(expr.subject)
        for _, body in expr.arms:
            yield from _iter_calls_expr(body)
    elif kind == "Lambda":
        # Лямбда — непрозрачное значение; тело не обходим для контрактов.
        return


def _contains_div(expr) -> bool:
    """Есть ли в выражении деление/остаток."""
    if expr is None:
        return False
    kind = type(expr).__name__
    if kind == "BinOp":
        return (expr.op in ("/", "%") or _contains_div(expr.left)
                or _contains_div(expr.right))
    if kind in ("Paren", "Old"):
        return _contains_div(expr.inner)
    if kind == "UnaryOp":
        return _contains_div(expr.operand)
    if kind == "Call":
        return any(_contains_div(a) for a in expr.args)
    if kind == "FieldAccess":
        return _contains_div(expr.obj)
    if kind == "Index":
        return _contains_div(expr.obj) or _contains_div(expr.index)
    if kind == "VecLit":
        return any(_contains_div(i) for i in expr.items)
    if kind == "StructLit":
        return any(_contains_div(v) for _, v in expr.fields)
    return False


def _stmts_contain_div(stmts) -> bool:
    for st in stmts:
        if isinstance(st, (Let, Assign, FieldAssign, Return)):
            if _contains_div(st.value):
                return True
        elif isinstance(st, ExprStmt):
            if _contains_div(st.expr):
                return True
        elif isinstance(st, If):
            if (_contains_div(st.cond) or _stmts_contain_div(st.then_branch)
                    or _stmts_contain_div(st.else_branch)):
                return True
        elif isinstance(st, While):
            if (_contains_div(st.cond) or _contains_div(st.invariant)
                    or _stmts_contain_div(st.body)):
                return True
        elif isinstance(st, For):
            if _contains_div(st.iterable) or _stmts_contain_div(st.body):
                return True
    return False


def _iter_calls_stmt(stmts):
    for st in stmts:
        if isinstance(st, (Let, Assign, FieldAssign, Return)):
            yield from _iter_calls_expr(st.value)
        elif isinstance(st, ExprStmt):
            yield from _iter_calls_expr(st.expr)
        elif isinstance(st, If):
            yield from _iter_calls_expr(st.cond)
            yield from _iter_calls_stmt(st.then_branch)
            yield from _iter_calls_stmt(st.else_branch)
        elif isinstance(st, While):
            yield from _iter_calls_expr(st.cond)
            if st.invariant is not None:
                yield from _iter_calls_expr(st.invariant)
            yield from _iter_calls_stmt(st.body)
        elif isinstance(st, For):
            yield from _iter_calls_expr(st.iterable)
            yield from _iter_calls_stmt(st.body)


def _mutating_param_indices(module):
    """Для каждой функции — индексы параметров, которые она может изменить.

    Прямое изменение поля параметра (`FieldAssign`) плюс транзитивно через
    вызовы: если параметр передан в функцию, меняющую соответствующий
    параметр, он тоже считается изменяемым (неподвижная точка).
    """
    funcs = {}
    if module is not None:
        for decl in module.decls:
            if isinstance(decl, Function):
                funcs[decl.name] = decl
    direct = {}
    calls = {}
    for name, fn in funcs.items():
        pidx = {p.name: i for i, p in enumerate(fn.params)}
        d = set()
        for st in _iter_stmt_nodes(fn.body):
            if isinstance(st, FieldAssign):
                obj = st.target.obj
                if isinstance(obj, Name) and obj.name in pidx:
                    d.add(pidx[obj.name])
        direct[name] = d
        calls[name] = list(_iter_calls_stmt(fn.body))
    mut = {name: set(s) for name, s in direct.items()}
    changed = True
    while changed:
        changed = False
        for name, fn in funcs.items():
            pidx = {p.name: i for i, p in enumerate(fn.params)}
            for callee, args in calls[name]:
                cidx = mut.get(callee)
                if not cidx:
                    continue
                for i, a in enumerate(args):
                    if i in cidx and isinstance(a, Name) and a.name in pidx:
                        j = pidx[a.name]
                        if j not in mut[name]:
                            mut[name].add(j)
                            changed = True
    return funcs, mut


# B36: Встроенные функции уровня ядра (BUILTINS в vm.py).
# Для верификатора у них тривиальный контракт: нет требований,
# результат — непрозрачный атом. Это снимает ошибку «нет контракта
# вызываемой функции» для стандартных операций.
_BUILTIN_NAMES = frozenset({"ord", "chr", "char_at", "map", "filter",
                             "fold", "len"})


def _builtin_contracts(module) -> dict:
    """Тривиальные контракты для встроенных функций."""
    contracts = {}
    for name in _BUILTIN_NAMES:
        contracts[name] = {
            "params": [],  # арность не проверяется у builtins
            "param_tys": [],
            "ret_ty": None,  # тип результата не важен для верификатора
            "requires": [],
            "ensures": [],
            "reassigned": set(),
            "mutates": set(),
            "measure": None,
        }
    return contracts


def _module_contracts(module, extra=None) -> dict:
    """name -> контракт функции по всем функциям модуля.

    `extra` — дополнительные контракты (например, предикаты трейтов,
    B37), которые перекрывают или дополняют модульные.
    """
    contracts = {}
    if module is None:
        return contracts
    # B36: тривиальные контракты для builtins
    contracts.update(_builtin_contracts(module))
    funcs, mut = _mutating_param_indices(module)
    for name, decl in funcs.items():
        pidx = {p.name: i for i, p in enumerate(decl.params)}
        mut_params = {p.name for p in decl.params if pidx[p.name] in mut[name]}
        contracts[name] = {
            "params": [p.name for p in decl.params],
            "param_tys": [getattr(p.ty, "name", None) for p in decl.params],
            "ret_ty": getattr(decl.return_ty, "name", None),
            "requires": list(decl.requires),
            "ensures": list(decl.ensures),
            "reassigned": _assigned_param_names(decl) | mut_params,
            "mutates": set(mut[name]),
            "measure": getattr(decl, "measure", None),
        }
    if extra:
        contracts.update(extra)
    return contracts


def _trait_predicate_contracts(module) -> dict:
    """B37: тривиальные контракты для предикатов трейтов.

    Каждый предикат трейта — чистая функция без требований и постусловий:
    результат — Bool (верификатор знает тип, но не знает, что именно
    проверяет предикат).
    """
    contracts = {}
    if module is None:
        return contracts
    from .ast import TraitDecl
    for decl in module.decls:
        if not isinstance(decl, TraitDecl):
            continue
        for pred_name, pred_params, _pred_body in decl.predicates:
            contracts[pred_name] = {
                "params": list(pred_params),
                "param_tys": [None] * len(pred_params),
                "ret_ty": "Bool",  # предикат возвращает Bool
                "requires": [],
                "ensures": [],
                "reassigned": set(),
                "mutates": set(),
                "measure": None,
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


def _trait_predicates(module) -> dict:
    """name -> список предикатов из трейтов модуля."""
    from .ast import TraitDecl
    preds = {}
    if module is None:
        return preds
    for decl in module.decls:
        if isinstance(decl, TraitDecl):
            # Собираем предикаты и инвариант трейта
            trait_preds = []
            if decl.invariant is not None:
                trait_preds.append(("invariant", decl.invariant))
            for pred_name, pred_params, pred_body in decl.predicates:
                trait_preds.append((pred_name, pred_body))
            preds[decl.name] = trait_preds
    return preds


def _module_enums(module) -> dict:
    """name -> EnumDecl по всем перечислениям модуля (B27)."""
    enums = {}
    if module is None:
        return enums
    for decl in module.decls:
        if isinstance(decl, EnumDecl):
            enums[decl.name] = decl
    return enums


def _function_calls(module) -> dict:
    """name -> множество имён функций, вызываемых из тела и `ensures`."""
    graph = {}
    if module is None:
        return graph
    for decl in module.decls:
        if not isinstance(decl, Function):
            continue
        targets = set()
        for callee, _args in _iter_calls_stmt(decl.body):
            targets.add(callee)
        for ens in decl.ensures:
            for callee, _args in _iter_calls_expr(ens):
                targets.add(callee)
        graph[decl.name] = targets
    return graph


def _cyclic_functions(module) -> set:
    """Функции, которые могут вызвать сами себя (прямо или косвенно).

    Контракт такой функции нельзя предполагать при проверке её собственного
    тела — это циклично и незвучно. Без аннотации `measure` они остаются с
    честным `unknown`; с `measure` — индукционная рамка (B21/B22): вызовы
    функций группы законны при строго убывающей мере, а полная индукция
    требует вторые-порядковых квантификаторов, которых у FM-prover'а нет, —
    поэтому допустимо только разворачивание одного шага убывания.
    """
    graph = _function_calls(module)
    cyclic = set()
    for name in graph:
        # DFS от непосредственных вызовов: возврат к `name` — цикл через `name`.
        stack = list(graph[name])
        seen = set()
        while stack:
            target = stack.pop()
            if target == name:
                cyclic.add(name)
                break
            if target in seen:
                continue
            seen.add(target)
            stack.extend(graph.get(target, ()))
    return cyclic


def _module_functions(module) -> dict:
    """name -> Function по всем объявлениям модуля."""
    funcs = {}
    if module is not None:
        for decl in module.decls:
            if isinstance(decl, Function):
                funcs[decl.name] = decl
    return funcs


def _recursion_partners(module, name) -> set:
    """SCC, содержащая `name`: имена функций, взаимно достижимых с ней.

    Для само-рекурсивной f множество равно `{f}`; для взаимной рекурсии
    f↔g — `{f, g}`.
    """
    graph = _function_calls(module)
    if name not in graph:
        return set()

    def reach(start):
        seen = set()
        stack = list(graph.get(start, ()))
        while stack:
            target = stack.pop()
            if target in seen:
                continue
            seen.add(target)
            stack.extend(graph.get(target, ()))
        return seen

    forward = reach(name)
    return {other for other in forward if name in reach(other)} | {name}


def _measure_var_names(expr, acc=None):
    """Имена переменных, реально входящих в выражение меры (B25).

    Возвращает множество имён из поддерживаемых выражений (Name/Paren/
    BinOp/UnaryOp); прочие узлы вне фрагмента меры и имён не добавляют.
    """
    if acc is None:
        acc = set()
    kind = type(expr).__name__
    if kind == "Name":
        acc.add(expr.name)
    elif kind == "Paren":
        _measure_var_names(expr.inner, acc)
    elif kind == "BinOp":
        _measure_var_names(expr.left, acc)
        _measure_var_names(expr.right, acc)
    elif kind == "UnaryOp":
        _measure_var_names(expr.operand, acc)
    return acc


def _measure_renaming_equiv(m1, params1, m2, params2):
    """Совпадают ли меры двух функций с точностью до переименования параметров?

    Мера (B24) — список компонент над параметрами соответствующей функции;
    совпадение означает, что длины одинаковы и существует биекция между
    множествами имён, которые мера реально использует, делающая каждую пару
    компонент структурно равной после переименования. Учитываются только
    используемые имена (B25), поэтому арности функций могут различаться
    (аккумулятор: `even(n)` ↔ `odd(n, acc)` с той же мерой `n`). Число имён
    мало — перебираем все биекции (перестановки).
    """
    if m1 is None or m2 is None:
        return m1 is m2
    if len(m1) != len(m2):
        return False
    names1 = set()
    for comp in m1:
        _measure_var_names(comp, names1)
    names2 = set()
    for comp in m2:
        _measure_var_names(comp, names2)
    if len(names1) != len(names2):
        return False
    if not names1 and not names2:
        # Мера-константа: переименовывать нечего, сравниваем как есть.
        return all(_exprs_renaming_equiv(c1, c2, {})
                   for c1, c2 in zip(m1, m2))
    for perm in permutations(names2):
        mapping = dict(zip(names1, perm))
        if all(_exprs_renaming_equiv(c1, c2, mapping)
               for c1, c2 in zip(m1, m2)):
            return True
    return False


def _exprs_renaming_equiv(e1, e2, mapping):
    """Структурное равенство выражений меры при переименовании параметров."""
    kind1 = type(e1).__name__
    kind2 = type(e2).__name__
    if kind1 != kind2:
        return False
    if kind1 == "Paren":
        return _exprs_renaming_equiv(e1.inner, e2.inner, mapping)
    if kind1 == "Name":
        return mapping.get(e1.name, e1.name) == e2.name
    if kind1 == "Literal":
        return type(e1.value) is type(e2.value) and e1.value == e2.value
    if kind1 == "BinOp":
        return (e1.op == e2.op
                and _exprs_renaming_equiv(e1.left, e2.left, mapping)
                and _exprs_renaming_equiv(e1.right, e2.right, mapping))
    if kind1 == "UnaryOp":
        return (e1.op == e2.op
                and _exprs_renaming_equiv(e1.operand, e2.operand, mapping))
    return False


def _induction_reason(module, fn):
    """Почему индукционная рамка (B21/B22/B23) не применима к `fn`; None — применима.

    Рамка требует:
    - fn попадает в цикл графа вызовов (иначе рекурсия не задействована);
    - аннотацию `measure` (убывающая мера);
    - для взаимной рекурсии (SCC из более чем одного узла) — общую меру:
      у всех функций группы `measure` должна быть совпадающей с точностью
      до переименования параметров (порядок задаёт единая мера; несовпадение
      не обосновано).
    """
    name = getattr(fn, "name", None)
    if name not in _cyclic_functions(module):
        return None
    if getattr(fn, "measure", None) is None:
        return (f"рекурсивная функция {name!r}: требуется индукция "
                "(цикл в графе вызовов; measure не задана)")
    partners = _recursion_partners(module, name)
    if len(partners) <= 1:
        return None
    # Взаимная рекурсия (B22): мера обязана быть общей по всей группе.
    decls = _module_functions(module)
    for other in sorted(partners):
        if other == name:
            continue
        other_decl = decls.get(other)
        other_measure = getattr(other_decl, "measure", None)
        if other_measure is None:
            return (f"взаимная рекурсия ({name!r} ↔ {other!r}): требуется "
                    f"индукция, у функции {other!r} measure не задана "
                    "(общая measure у всех функций группы)")
        if not _measure_renaming_equiv(fn.measure, fn.params,
                                       other_measure, other_decl.params):
            return (f"взаимная рекурсия ({name!r} ↔ {other!r}): measure "
                    "функций группы не совпадают даже с точностью до "
                    "переименования параметров — нужна общая measure "
                    "(одно и то же выражение с точностью до имён параметров)")
    return None


def _bind_params(fn, structs) -> dict:
    """Пред-состояние: параметры-скаляры — свободные переменные, записи —
    `_Struct` со свободными атомами `name$field` (значения на входе)."""
    env = {}
    for p in fn.params:
        ty = getattr(p.ty, "name", None)
        decl = structs.get(ty)
        if decl is not None:
            env[p.name] = _Struct(
                ty, {f: Lin.var(f"{p.name}${f}") for f in _int_field_names(decl)},
                ref=_next_ref())
        elif ty == "Vec":
            env[p.name] = _Vec(Lin.var(p.name))
        else:
            env[p.name] = Lin.var(p.name)
    return env


class _CallContext:
    """Состояние модульной проверки: контракты, факты, обязательства."""

    def __init__(self, contracts, structs=None, enums=None):
        self.contracts = contracts
        self.structs = structs or {}
        self.enums = enums or {}
        # Реестр вариантов (B30): имя -> список типов полей. Нужен, чтобы
        # конструктор варианта был чистым значением, а не «нет контракта».
        self.variants = {}
        for decl in self.enums.values():
            for v in decl.variants:
                self.variants.setdefault(v.name, list(v.fields))
        for name, arity in (("None", 0), ("Some", 1), ("Ok", 1), ("Err", 1)):
            self.variants.setdefault(name, [None] * arity)
        self.facts: List[Formula] = []        # накопленные гипотезы
        self.obligations = []                 # (снимок фактов, цель, метка)
        self.fresh = 0
        self.expanding = set()                # защита от рекурсии контрактов
        self.tainted = set()                  # ref записей, изменённых вызовом
        self.div_cache = {}                   # ключ (числитель, k) -> (q, axiom)
        self.mod_cache = {}                   # ключ -> аксиома диапазона остатка
        # Индукция (B21/B22/B24): имена функций индуктивной группы (SCC графа
        # вызовов с общей measure), меры (кортеж компонент, B24) и пред-состояние
        # параметров. Заполняется только для индуктивно проверяемой функции;
        # иначе None.
        self.inductive_group: set = None
        self.inductive_measure = None
        self.inductive_params = {}

    def fresh_value(self, ty, base: str):
        """Свежее значение объявленного типа `ty` (атомы/поля-атомы)."""
        self.fresh += 1
        n = self.fresh
        decl = self.structs.get(ty)
        if decl is not None:
            return _Struct(ty, {f: Lin.var(f"{base}${f}$c{n}")
                                for f in _int_field_names(decl)},
                           ref=_next_ref())
        if ty == "Vec":
            return _Vec(Lin.var(f"{base}$c{n}"), ref=_next_ref())
        return Lin.var(f"{base}$c{n}")

    def fresh_vector(self, length, base: str):
        """Свежий вектор заданной длины (линейная форма + атом-идентичность)."""
        self.fresh += 1
        return _Vec(length, ref=_next_ref())


class _Opaque:
    """Непрозрачное значение (lambda, замыкание)."""
    def __init__(self, kind: str = "opaque"):
        self.kind = kind


# ---------------------------------------------------------------------------
# Подстановка: AST-выражение -> линейная форма / запись / Formula
# ---------------------------------------------------------------------------

class _Lin:
    """Парсер значений из AST поверх подстановочного окружения.

    `env` — имя -> Lin | _Struct | _Vec (текущее состояние); `pre` —
    пред-состояние (для `old(...)`); `ctx` — контекст контрактов/типов
    (для вызовов и литералов записей; None — вне фрагмента).
    `types` — имя -> TypeRef (для распознавания Vec<T> в параметрах);
    `lin(...)` требует целое; `value(...)` возвращает и записи.
    """

    def __init__(self, env, pre, ctx=None, types=None):
        self.env = env
        self.pre = pre
        self.ctx = ctx
        self.types = dict(types or {})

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
            callee = expr.callee
            if (isinstance(callee, FieldAccess) and callee.field == "len"
                    and len(expr.args) == 1):
                # Встроенная функция длины вектора: xs.len().
                return self._len(callee.obj)
            if (isinstance(callee, FieldAccess) and callee.field == "push"
                    and len(expr.args) >= 1):
                # Встроенный метод вектора: xs.push(v).
                return self._push(callee.obj, expr.args[1:])
            return self._call(expr)
        if kind == "FieldAccess":
            return self._field(expr)
        if kind == "StructLit":
            return self._struct_lit(expr)
        if kind == "VecLit":
            return self._vec_lit(expr)
        if kind == "Index":
            return self._index(expr)
        if kind == "Lambda":
            # Lambda — непрозрачное значение в верификаторе
            return self._opaque_value(expr)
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
                # Ackermann encoding: нелинейное произведение a * b —
                # свежий атом prod$<ref>, связанный только тем, что
                # (a * b) == (a * b). Никаких линейных фактов о a, b
                # и prod не добавляем: звук по построению. Консистентность
                # в рамках одного обязательства обеспечивает кэш.
                return self._prod_atom(left, right)
            if expr.op == "/":
                return self._div(left, right, expr)
            if expr.op == "%":
                return self._mod(left, right, expr)
            raise UnsupportedError(f"не линейная операция: {expr.op!r}")
        raise UnsupportedError(f"выражение вне фрагмента: {expr!r}")

    # --- деление и остаток ------------------------------------------------

    @staticmethod
    def _int_const(lin: Lin, expr):
        """Целочисленное значение константы-делителя или UnsupportedError."""
        if not lin.is_const():
            raise UnsupportedError(
                "деление/остаток на не-константу вне фрагмента")
        if lin.const.denominator != 1:
            raise UnsupportedError("деление на нецелую константу")
        return int(lin.const)

    def _div(self, numer: Lin, divisor: Lin, expr) -> Lin:
        """`numer / k` (k — целая константа) как свежий атом частного.

        Добавляет в гипотезы точную для целых аксиому усечения к нулю:
        q = trunc(n/k) ⇔ (n ≥ 0 ∧ kq ≤ n ≤ kq+k−1) ∨
                        (n < 0 ∧ kq−k+1 ≤ n ≤ kq)  (k > 0).
        Отношение ослаблено до ℚ, поэтому доказательство остаётся звукным.
        """
        if self.ctx is None:
            raise UnsupportedError("деление вне контекста верификатора")
        k = self._int_const(divisor, expr)
        if k == 0:
            raise UnsupportedError("деление на ноль вне фрагмента")
        if k < 0:
            # trunc(n/k) = -trunc(n/|k|)
            return self._div(numer, Lin.const(-k), expr).negated()
        cache = self.ctx.div_cache
        key = (numer.coeffs, numer.const, k)
        if key in cache:
            name, axiom = cache[key]
            if axiom not in self.ctx.facts:
                self.ctx.facts.append(axiom)
            return Lin.var(name)
        # Имя глобально уникально: контексты requires и тела не должны
        # столкнуться на одном атоме для разных числителей.
        name = f"quot${_next_ref()}"
        q = Lin.var(name)
        kq = q.scaled(k)
        n = numer
        axiom = Formula("or", [
            Formula("and", [
                cmp_formula(">=", n, Lin.const(0)),
                cmp_formula("<=", kq, n),
                cmp_formula("<=", n, kq.added(Lin.const(k - 1))),
            ]),
            Formula("and", [
                cmp_formula("<", n, Lin.const(0)),
                cmp_formula("<=", kq.subtracted(Lin.const(k - 1)), n),
                cmp_formula("<=", n, kq),
            ]),
        ])
        cache[key] = (name, axiom)
        if axiom not in self.ctx.facts:
            self.ctx.facts.append(axiom)
        return q

    def _prod_atom(self, left: Lin, right: Lin) -> Lin:
        """Ackermann-атом нелинейного произведения `left * right`.

        Кэш на ключ из структурных представлений left и right:
        одинаковые произведения в рамках одного контекста (одного
        обязательства) получают один и тот же атом — это позволяет
        доказать `(a*b) == (a*b)`, не нарушая звукости. Разные
        произведения — разные атомы, между которыми нет фактов.

        Кэш живёт на _Lin (на обход), а не на _Ctx: при каждом вызове
        `_Lin` создаётся заново, но ключ стабилен.
        """
        key = (left.coeffs, left.const, right.coeffs, right.const)
        if not hasattr(self, '_prod_cache'):
            self._prod_cache = {}
        atom = self._prod_cache.get(key)
        if atom is None:
            name = f"prod${_next_ref()}"
            atom = Lin.var(name)
            self._prod_cache[key] = atom
        return atom

    def _mod(self, numer: Lin, divisor: Lin, expr) -> Lin:
        """`numer % k`: r = n − k·q (q = trunc(n/k)); остаток со знаком n."""
        if self.ctx is None:
            raise UnsupportedError("остаток вне контекста верификатора")
        k = self._int_const(divisor, expr)
        if k == 0:
            raise UnsupportedError("деление на ноль вне фрагмента")
        q = self._div(numer, Lin.const(k), expr)
        r = numer.subtracted(q.scaled(k))
        ak = abs(k)
        if ak <= 8:
            # Точный диапазон остатка: |r| < |k|, знак r = знак n.
            key = (numer.coeffs, numer.const, k)
            axiom = self.ctx.mod_cache.get(key)
            if axiom is None:
                pos = [cmp_formula("==", r, Lin.const(i)) for i in range(ak)]
                neg = [cmp_formula("==", r, Lin.const(-i)) for i in range(ak)]
                axiom = Formula("or", [
                    Formula("and", [cmp_formula(">=", numer, Lin.const(0)),
                                    Formula("or", pos)]),
                    Formula("and", [cmp_formula("<", numer, Lin.const(0)),
                                    Formula("or", neg)]),
                ])
                self.ctx.mod_cache[key] = axiom
            if axiom not in self.ctx.facts:
                self.ctx.facts.append(axiom)
        return r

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
        if self.ctx is not None and obj.ref in self.ctx.tainted:
            raise UnsupportedError(
                f"поле {expr.field!r}: запись могла быть изменена вызовом")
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
        return _Struct(expr.name, fields, ref=_next_ref())

    def register_calls(self, expr) -> None:
        """Зарегистрировать обязательства/факты вызовов в выражении."""
        kind = type(expr).__name__
        if kind == "MatchExpr":
            raise UnsupportedError(
                "match в этой позиции не верифицируется")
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
        elif kind == "Index":
            self.register_calls(expr.obj)
            self.register_calls(expr.index)
        elif kind == "VecLit":
            for item in expr.items:
                self.register_calls(item)
        elif kind == "StructLit":
            for _, value in expr.fields:
                self.register_calls(value)

    def fresh_vector(self, length, base: str):
        """Свежий вектор заданной длины (линейная форма + атом-идентичность)."""
        self.fresh += 1
        return _Vec(length, ref=_next_ref())

    def _vec_lit(self, expr):
        """Литерал вектора: свежая длина = числу элементов."""
        ctx = self.ctx
        return ctx.fresh_vector(Lin.const(len(expr.items)), "vec")

    def _opaque_value(self, expr):
        """Непрозрачное значение (lambda, замыкание и т.п.)."""
        ctx = self.ctx
        # Для лямбд создаём специальный непрозрачный атом,
        # который можно распознать при вызове.
        return _Opaque("lambda")

    def _vec_push(self, obj, args):
        """`xs.push(v)`: новый вектор длины len(xs)+1, новый ref."""
        val = self.value(obj)
        if not isinstance(val, _Vec):
            raise UnsupportedError("push: аргумент не вектор")
        for a in args:
            self.value(a)
        return self._fresh_vector(val.length.added(Lin.const(1)), "push")

    def _len(self, obj) -> Lin:
        """`xs.len()` — длина вектора (линейная форма)."""
        val = self.value(obj)
        if not isinstance(val, _Vec):
            raise UnsupportedError("len: аргумент не вектор")
        return val.length

    def _push(self, obj, args):
        """`xs.push(v)`: новый вектор длины len(xs)+1, новый ref."""
        val = self.value(obj)
        if not isinstance(val, _Vec):
            raise UnsupportedError("push: аргумент не вектор")
        for a in args:
            self.value(a)
        return self._fresh_vector(val.length.added(Lin.const(1)), "push")

    def _fresh_vector(self, length, base: str):
        """Свежий вектор заданной длины (линейная форма + атом-идентичность)."""
        return _Vec(length, ref=_next_ref())

    def _index(self, expr):
        """`xs[i]`: свежий атом элемента при доказуемо корректном индексе.

        Индекс должен быть константой (иначе — честный `unknown`);
        корректность `0 <= i < len` проверяется по гипотезам контекста.
        """
        val = self.value(expr.obj)
        if not isinstance(val, _Vec):
            raise UnsupportedError("индексация: объект не вектор")
        idx = self._as_lin(self.value(expr.index), expr.index)
        i = self._int_const(idx, expr.index)
        length = self._as_lin(val.length, expr)
        # Аксиома корректности индекса: Γ ⊨ 0 <= i < len.
        ok = Formula("and", [
            cmp_formula(">=", idx, Lin.const(0)),
            cmp_formula("<", idx, length),
        ])
        if not self._holds(ok):
            raise UnsupportedError(
                f"индекс {i} вне фрагмента: не доказано 0 <= i < len")
        name = f"elem${val.ref}${i}"
        return Lin.var(name)

    def _holds(self, formula: Formula) -> bool:
        """Гипотезы контекста ⊨ formula? (без накопления обязательства)."""
        ctx = self.ctx
        if ctx is None:
            return False
        saved = ctx.facts
        try:
            return prove(list(saved), formula)
        finally:
            ctx.facts = saved

    def _call(self, call):
        """Вызов f(args): обязательство requires + факты ensures."""
        ctx = self.ctx
        if ctx is None:
            raise UnsupportedError("вызов функции вне контекста контрактов")
        callee = call.callee
        # Встроенные методы/функции вектора: xs.len() и xs.push(v).
        if isinstance(callee, FieldAccess):
            if callee.field == "len" and not call.args:
                return self._len(callee.obj)
            if callee.field == "push" and len(call.args) >= 1:
                return self._push(callee.obj, call.args[1:])
        if not isinstance(callee, Name):
            raise UnsupportedError("вызов не по имени функции")
        name = call.callee.name
        contract = ctx.contracts.get(name)
        # B31: вызов лямбды — непрозрачное значение.
        # Лямбды связываются через let и хранятся в окружении как
        # непрозрачные атомы; вызов не требует контракта.
        if contract is None and name in self.env:
            val = self.env[name]
            # Лямбда — непрозрачный вызов.
            if isinstance(val, _Opaque):
                for a in call.args:
                    self.value(a)
                return ctx.fresh_value(None, name)
        if contract is None and name in ctx.variants:
            # B30: конструктор варианта — чистое значение. Аргументы
            # вычисляются (их вызовы дают свои обязательства), результат —
            # непрозрачный атом значения перечисления.
            fields = ctx.variants[name]
            if len(call.args) != len(fields):
                raise UnsupportedError(
                    f"конструктор {name}: несовпадение арности")
            for a in call.args:
                self.value(a)
            return ctx.fresh_value(None, name)
        if contract is None:
            raise UnsupportedError(
                f"нет контракта вызываемой функции {name!r}")
        # B36: для builtins арность не проверяется — у них тривиальный
        # контракт с пустыми params, но реальные вызовы имеют аргументы.
        if name not in _BUILTIN_NAMES and len(call.args) != len(contract["params"]):
            raise UnsupportedError(f"вызов {name}: несовпадение арности")
        arg_vals = [self.value(a) for a in call.args]
        # Ссылочная семантика: если вызываемый может изменить запись-аргумент,
        # её поля после вызова непрозрачны (считать мутацию нельзя).
        for i, a in enumerate(arg_vals):
            if i in contract.get("mutates", ()) and isinstance(a, _Struct):
                ctx.tainted.add(a.ref)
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
        # B21/B22: вызов функции индуктивной группы с measure законен, если мера
        # строго убывает в точке этого вызова — рамка индукции по мере
        # (см. plans/B21, plans/B22).
        inductive = (ctx.inductive_group is not None
                     and name in ctx.inductive_group
                     and ctx.inductive_measure is not None)
        if inductive:
            # B23/B24: убывание сравнивает меру вызываемой функции (на
            # аргументах вызова) с мерой кадра (на параметрах кадра); для
            # группы с общей мерой (с точностью до переименования параметров)
            # это одно и то же количество. Мера — кортеж компонент, порядок
            # лексикографический (B24):
            #   m(a) < m(p)  ⇔  m₁(a)<m₁(p) ∨ (m₁(a)=m₁(p) ∧ m₂(a)<m₂(p)) ∨ …
            callee_measure = contract.get("measure")
            if callee_measure is None:
                raise UnsupportedError(
                    f"рамка индукции: у вызываемой функции {name!r} нет меры")
            frame_measure = ctx.inductive_measure
            if len(callee_measure) != len(frame_measure):
                raise UnsupportedError(
                    f"рамка индукции: у {name!r} мера другой длины")
            callee_lin = _Lin(pre_env, pre_env, ctx)
            frame_lin = _Lin(ctx.inductive_params, ctx.inductive_params, ctx)
            callee_comps = [callee_lin.lin(c) for c in callee_measure]
            frame_comps = [frame_lin.lin(c) for c in frame_measure]
            disjuncts = []
            eqs = []
            for mc, mf in zip(callee_comps, frame_comps):
                lt = cmp_formula("<", mc, mf)     # m_i(a) < m_i(p)
                disjuncts.append(
                    Formula("and", eqs + [lt]) if eqs else lt)
                eqs.append(cmp_formula("==", mc, mf))
            goal = (disjuncts[0] if len(disjuncts) == 1
                    else Formula("or", disjuncts))
            ctx.obligations.append(
                (list(ctx.facts), goal, f"вызов {name}(): убывание меры"))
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


@dataclass
class _Outcome:
    """Итог одного пути исполнения: состояние, факты, возврат.

    `done=True` — путь завершён `return`; `done=False` — блок закончился
    без возврата (продолжение следует за `if`).
    """

    env: dict
    facts: list
    ret: object
    done: bool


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

    def __init__(self, params, ctx, types=None):
        self.params = dict(params)   # пред-состояние (для old(...))
        self.post = dict(params)     # текущее состояние пути (Lin | _Struct)
        self.ctx = ctx
        self.types = dict(types or {})  # имя -> TypeRef (для payload match, B28)
        self.invariants = []         # dict-и инвариантов циклов
        self.outcomes = []           # List[_Outcome] — пути исполнения
        self.max_paths = 64          # предел разветвлений
        self.match_count = 0         # счётчик match-выражений (уникальные теги)
        self.for_count = 0           # счётчик for-циклов (служебные имена)

    def _make_lin(self, env, pre=None):
        """Создать _Lin с текущим контекстом и типами."""
        return _Lin(env, pre or {}, self.ctx, self.types)

    # --- обход statements -------------------------------------------------

    def walk(self, stmts) -> None:
        """Выполнить тело: набор путей исполнения в `self.outcomes`."""
        self.outcomes = self._exec(list(stmts), dict(self.params),
                                   list(self.ctx.facts))

    def _exec(self, stmts, env, facts):
        """Выполнить блок из состояния (env, facts) -> List[_Outcome].

        `If` разветвляет пути; ветвь, не завершённая `return`, продолжает
        выполнение с последующими statement'ами.
        """
        self.post = env
        self.ctx.facts = facts
        for i, st in enumerate(stmts):
            if isinstance(st, Let):
                if isinstance(st.value, MatchExpr):
                    return self._exec_match_binding(st, stmts[i + 1:])
                self.post[st.name] = self._value(st.value)
                self.types[st.name] = st.ty
            elif isinstance(st, Assign):
                if isinstance(st.value, MatchExpr):
                    return self._exec_match_binding(st, stmts[i + 1:])
                self.post[st.name] = self._value(st.value)
            elif isinstance(st, Return):
                if isinstance(st.value, MatchExpr):
                    return self._exec_match_return(st)
                val = None if st.value is None else self._value(st.value)
                return [_Outcome(dict(self.post), list(self.ctx.facts),
                                 val, True)]
            elif isinstance(st, While):
                self._walk_while(st)
            elif isinstance(st, If):
                return self._exec_if(st, stmts[i + 1:])
            elif isinstance(st, For):
                self._walk_for(st)
            elif isinstance(st, FieldAssign):
                self._assign_field(st)
            elif isinstance(st, ExprStmt):
                if isinstance(st.expr, MatchExpr):
                    return self._exec_match_stmt(st, stmts[i + 1:])
                # Выражение-statement: на линейное состояние не влияет,
                # но обязательства вызовов внутри него — влияют.
                self._walk_calls(st.expr)
            else:
                raise UnsupportedError(
                    f"конструкция не верифицируется: {type(st).__name__}")
        return [_Outcome(dict(self.post), list(self.ctx.facts), None, False)]

    def _exec_if(self, st, rest):
        """Разветвить на then/else; незавершённые ветви продолжить в rest."""
        base_env = dict(self.post)
        cond = self._boolean(st.cond, base_env)
        base_facts = list(self.ctx.facts)  # плюс аксиомы деления из cond
        then_outs = self._exec(st.then_branch, dict(base_env),
                               base_facts + [cond])
        else_outs = self._exec(st.else_branch, dict(base_env),
                               base_facts + [negate(cond)])
        results = []
        for out in then_outs + else_outs:
            if out.done:
                results.append(out)
            else:
                results.extend(self._exec(rest, dict(out.env),
                                          list(out.facts)))
            if len(results) > self.max_paths:
                raise UnsupportedError("слишком много ветвей исполнения")
        return results

    # --- match (B27) ------------------------------------------------------

    def _eval_expr_paths(self, expr, env, facts):
        """Значения выражения по путям match-ветвей (B27).

        Для не-match — один путь `(значение, env, факты)`; для `MatchExpr`
        — по пути на достижимую ветвь, с тегом варианта, payload-привязками
        и отрицаниями предыдущих дискриминантов. Вложенные match в теле
        ветви разворачиваются рекурсивно.
        """
        saved = self.ctx.facts
        try:
            return self._eval_expr_paths_inner(expr, env, facts)
        finally:
            self.ctx.facts = saved

    def _eval_expr_paths_inner(self, expr, env, facts):
        if not isinstance(expr, MatchExpr):
            self.ctx.facts = list(facts)
            val = _Lin(env, self.params, self.ctx, self.types).value(expr)
            return [(val, env, list(self.ctx.facts))]
        results = []
        for arm_env, arm_facts, body in self._match_arms(expr, env, facts):
            results.extend(
                self._eval_expr_paths_inner(body, arm_env, arm_facts))
            if len(results) > self.max_paths:
                raise UnsupportedError("слишком много ветвей исполнения")
        return results

    def _match_variants(self, expr):
        """Определить вид match: ("int", None, None) или ("enum", индексы, k).

        Перечисление находится по именам шаблонов среди всех enum модуля либо
        среди встроенных Option/Result. Неисчерпывающий match — `unknown`:
        верификатор не полагается на тайпер.
        """
        names = []
        literals = False
        wildcard = False
        for pattern, _body in expr.arms:
            if isinstance(pattern, PatternName):
                if pattern.name == "_":
                    wildcard = True
                else:
                    names.append(pattern.name)
            elif isinstance(pattern, PatternCall):
                names.append(pattern.name)
            elif pattern.literal is not None:
                literals = True
            else:
                raise UnsupportedError("неизвестный шаблон match")
        if names and literals:
            raise UnsupportedError("match: смешаны варианты и литералы")
        if not names:
            if not wildcard:
                raise UnsupportedError("match: не исчерпывающий")
            return ("int", None, None, None)
        used = set(names)
        enum_decls = list(self.ctx.enums.values())
        supers = [d for d in enum_decls
                  if used <= {v.name for v in d.variants}]
        exact = [d for d in supers
                 if used == {v.name for v in d.variants}]
        if len(exact) == 1:
            order = [v.name for v in exact[0].variants]
            fields = {v.name: list(v.fields) for v in exact[0].variants}
            return ("enum", {n: i for i, n in enumerate(order)},
                    len(order), fields)
        if len(exact) > 1:
            raise UnsupportedError("match: неоднозначное перечисление")
        if supers:
            if not wildcard:
                raise UnsupportedError("match: не исчерпывающий")
            if len(supers) == 1:
                order = [v.name for v in supers[0].variants]
                fields = {v.name: list(v.fields)
                          for v in supers[0].variants}
                return ("enum", {n: i for i, n in enumerate(order)},
                        len(order), fields)
            raise UnsupportedError("match: неоднозначное перечисление")
        if used <= {"Some", "None"}:
            if not wildcard and used != {"Some", "None"}:
                raise UnsupportedError("match: не исчерпывающий")
            return ("enum", {"None": 0, "Some": 1}, 2, None)
        if used <= {"Ok", "Err"}:
            if not wildcard and used != {"Ok", "Err"}:
                raise UnsupportedError("match: не исчерпывающий")
            return ("enum", {"Ok": 0, "Err": 1}, 2, None)
        raise UnsupportedError("match: не удалось определить перечисление")

    def _type_of(self, expr):
        """TypeRef простого имени, если он отслеживается (B28)."""
        if isinstance(expr, Name):
            return self.types.get(expr.name)
        return None

    def _payload_types(self, subject_expr, variant, variant_fields):
        """Типы полей варианта: из EnumDecl либо из Option/Result-субъекта."""
        if variant_fields is not None:
            return list(variant_fields.get(variant, ()))
        ty = self._type_of(subject_expr)
        name = getattr(ty, "name", None) if ty is not None else None
        args = list(getattr(ty, "args", ())) if ty is not None else []
        if name == "Option":
            return [args[0]] if args else []
        if name == "Result":
            if variant == "Ok":
                return [args[0]] if len(args) >= 1 else []
            return [args[1]] if len(args) >= 2 else []
        return []

    def _payload_value(self, ty, base):
        """Значение payload по объявленному типу: запись с инвариантом или атом.

        Для типа-записи поля — свежие атомы, а инвариант типа добавляется
        гипотезой ветви (корректное значение типа ему удовлетворяет, как у
        параметров-записей, B16). Прочие типы — непрозрачный линейный атом.
        """
        name = getattr(ty, "name", None) if ty is not None else None
        decl = self.ctx.structs.get(name) if name is not None else None
        if decl is None:
            return Lin.var(base), []
        fields = {f: Lin.var(f"{base}${f}") for f in _int_field_names(decl)}
        value = _Struct(name, fields, ref=_next_ref())
        facts = []
        if decl.invariant is not None:
            before = len(self.ctx.facts)
            try:
                formula = _Bool(_Lin(fields, fields, self.ctx)).boolean(
                    decl.invariant)
            except UnsupportedError:
                # Нелинейный/внефрагментный инвариант — без гипотезы
                # (неполнота, не звук).
                return value, facts
            facts.append(formula)
            facts.extend(self.ctx.facts[before:])
        return value, facts

    def _pattern_info(self, pattern, kind, index, subject, tag, m,
                      payload_types=None):
        """Дискриминант, payload-привязки и дополнительные условия шаблона.

        Возвращает `(discriminant | None, bindings, conds)`; `None` —
        wildcard (ветвь всеохватна, последующие недостижимы).
        """
        if isinstance(pattern, PatternName):
            if pattern.name == "_":
                return (None, {}, [])
            if kind != "enum":
                raise UnsupportedError(
                    "match: именованный шаблон над Int")
            if pattern.name not in index:
                raise UnsupportedError(
                    f"match: вариант {pattern.name!r} не найден")
            disc = cmp_formula("==", tag, Lin.const(index[pattern.name]))
            return (disc, {}, [])
        if pattern.literal is not None:
            if kind != "int" or subject is None:
                raise UnsupportedError(
                    "match: литеральный шаблон над перечислением")
            lit = pattern.literal
            if isinstance(lit, bool) or not isinstance(lit, int):
                raise UnsupportedError("match: не целый литерал")
            disc = cmp_formula("==", subject, Lin.const(lit))
            return (disc, {}, [])
        if isinstance(pattern, PatternCall):
            if kind != "enum":
                raise UnsupportedError(
                    "match: конструктор в литеральном match")
            if pattern.name not in index:
                raise UnsupportedError(
                    f"match: вариант {pattern.name!r} не найден")
            disc = cmp_formula("==", tag, Lin.const(index[pattern.name]))
            bindings = {}
            conds = []
            tys = payload_types or []
            for j, sub in enumerate(pattern.subs):
                ty = tys[j] if j < len(tys) else None
                payload, extra = self._payload_value(
                    ty, f"match${m}${pattern.name}${j}")
                conds.extend(extra)
                if isinstance(sub, PatternName):
                    if sub.name == "_":
                        continue
                    bindings[sub.name] = payload
                elif sub.literal is not None:
                    lit = sub.literal
                    if isinstance(lit, bool) or not isinstance(lit, int):
                        raise UnsupportedError("match: не целый литерал")
                    if not isinstance(payload, Lin):
                        raise UnsupportedError(
                            "match: литерал против нелинейного payload")
                    conds.append(cmp_formula("==", payload, Lin.const(lit)))
                else:
                    raise UnsupportedError(
                        "match: вложенные шаблоны не верифицируются")
            return (disc, bindings, conds)
        raise UnsupportedError("неизвестный шаблон match")

    def _match_arms(self, expr, env, facts):
        """Развернуть match в пути `(env, facts, тело_ветви)` (B27).

        Тег варианта — свежий целочисленный атом с фактом диапазона
        `0 <= tag <= k-1` (у значения ровно один вариант). К фактам пути
        добавляются дискриминант этой ветви и отрицания дискриминантов
        предыдущих — так wildcard знает, что предыдущие шаблоны не подошли.
        """
        self.ctx.facts = list(facts)
        kind, index, k, variant_fields = self._match_variants(expr)
        # Субъект вычисляется всегда: вызовы внутри него обязаны дать свои
        # requires/факты, иначе субъект-вызов был бы незвучно пропущен.
        subj_val = _Lin(env, self.params, self.ctx).value(expr.subject)
        subject = None
        if kind == "int":
            subject = _Lin._as_lin(subj_val, expr.subject)
        base_facts = list(self.ctx.facts)
        self.match_count += 1
        m = self.match_count
        tag = Lin.var(f"match${m}$tag")
        range_facts = []
        if kind == "enum":
            range_facts = [
                cmp_formula(">=", tag, Lin.const(0)),
                cmp_formula("<=", tag, Lin.const(k - 1)),
            ]
        previous = []
        paths = []
        for pattern, body in expr.arms:
            variant = None
            if isinstance(pattern, (PatternName, PatternCall)):
                variant = pattern.name
            payload_types = None
            if kind == "enum" and variant not in (None, "_"):
                payload_types = self._payload_types(
                    expr.subject, variant, variant_fields)
            disc, bindings, conds = self._pattern_info(
                pattern, kind, index, subject, tag, m, payload_types)
            arm_env = dict(env)
            arm_env.update(bindings)
            arm_facts = (list(base_facts) + range_facts
                         + ([disc] if disc is not None else [])
                         + previous + conds)
            paths.append((arm_env, arm_facts, body))
            if disc is None:
                # wildcard: последующие ветви статически недостижимы.
                break
            previous = previous + [negate(disc)]
        return paths

    def _exec_match_return(self, st):
        base_env = dict(self.post)
        base_facts = list(self.ctx.facts)
        outs = []
        for val, env, facts in self._eval_expr_paths(
                st.value, base_env, base_facts):
            outs.append(_Outcome(dict(env), list(facts), val, True))
        return outs

    def _exec_match_binding(self, st, rest):
        base_env = dict(self.post)
        base_facts = list(self.ctx.facts)
        results = []
        for val, env, facts in self._eval_expr_paths(
                st.value, base_env, base_facts):
            # Окружение — исходное: payload-имена ветви локальны.
            self.post = dict(base_env)
            self.ctx.facts = list(facts)
            self.post[st.name] = val
            self.types[st.name] = st.ty
            results.extend(
                self._exec(rest, dict(self.post), list(self.ctx.facts)))
            if len(results) > self.max_paths:
                raise UnsupportedError("слишком много ветвей исполнения")
        return results

    def _exec_match_stmt(self, st, rest):
        base_env = dict(self.post)
        base_facts = list(self.ctx.facts)
        results = []
        for _val, env, facts in self._eval_expr_paths(
                st.expr, base_env, base_facts):
            # Payload-привязки ветви не выходят за пределы match.
            results.extend(self._exec(rest, dict(base_env), list(facts)))
            if len(results) > self.max_paths:
                raise UnsupportedError("слишком много ветвей исполнения")
        return results

    def _walk_calls(self, expr, env=None) -> None:
        """Найти и проверить вызовы внутри statement-выражения.

        `env` — состояние, в котором вычисляется выражение (по умолчанию
        пост-состояние; в теле цикла — символьный `step_env`).
        """
        state = self.post if env is None else env
        _Lin(state, self.params, self.ctx).register_calls(expr)

    def _assign_field(self, st) -> None:
        """`m.f = e`: обновить поле записи и перепроверить инвариант типа.

        VM передаёт записи по ссылке; если в пост-состоянии есть другое
        имя с тем же `ref`, мутация задела бы и его — честный `unknown`.
        """
        obj = st.target.obj
        if not isinstance(obj, Name):
            raise UnsupportedError(
                "присваивание вложенному полю не верифицируется")
        name = obj.name
        cur = self.post.get(name)
        if not isinstance(cur, _Struct):
            raise UnsupportedError(f"присваивание полю не-записи {name!r}")
        for other, val in self.post.items():
            if other != name and isinstance(val, _Struct) and val.ref == cur.ref:
                raise UnsupportedError(
                    "алиасинг записей при присваивании полю")
        field = st.target.field
        if field not in cur.fields:
            raise UnsupportedError(
                f"поле {field!r} вне линейного фрагмента")
        new_val = _Lin(self.post, self.params, self.ctx).lin(st.value)
        updated = dict(cur.fields)
        updated[field] = new_val
        self.post[name] = _Struct(cur.name, updated, ref=cur.ref)
        decl = self.ctx.structs.get(cur.name)
        if decl is not None and decl.invariant is not None:
            inv_env = dict(updated)
            goal = _Bool(_Lin(inv_env, inv_env, self.ctx)).boolean(
                decl.invariant)
            self.ctx.obligations.append(
                (list(self.ctx.facts), goal,
                 f"инвариант типа {cur.name} после присваивания"))

    def _walk_while(self, st) -> None:
        if st.invariant is None:
            raise UnsupportedError("цикл без инварианта не верифицируется")
        if (_contains_div(st.cond) or _contains_div(st.invariant)
                or _stmts_contain_div(st.body)):
            # Атом частного привязан к символьному состоянию; подстановка
            # одного витка его бы не обновила — держим цикл вне фрагмента.
            raise UnsupportedError(
                "деление/остаток в цикле не верифицируется")
        entry_env = dict(self.post)
        entry_facts = list(self.ctx.facts)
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
        entry_ctx_facts = self.ctx.facts
        base_facts = list(entry_ctx_facts) + [inv, cond]
        try:
            paths = self._walk_step_block(
                st.body,
                {"env": dict(sym_env), "conds": [], "assigned": set(),
                 "declared": {}, "facts": []},
                base_facts)
        finally:
            # Восстанавливаем исходный список фактов (шаги цикла вели свои).
            self.ctx.facts = entry_ctx_facts
        if not paths:
            raise UnsupportedError("тело цикла без путей исполнения")
        # Присвоенные имена объединяются по путям: после цикла они
        # непрозрачны (значение зависит от пути). Объявленные в теле
        # переменные наружу не выходят.
        assigned = set()
        declared = {}
        for path in paths:
            assigned |= path["assigned"]
            for name, prev in path["declared"].items():
                declared.setdefault(name, prev)
        step_env = paths[0]["env"]
        # I′ — формула инварианта с подстановкой выражений одного витка,
        # отдельно на каждый путь исполнения (B26).
        inv_posts = [(_subst_formula(inv, path["env"]), path["conds"],
                      path["facts"])
                     for path in paths]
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
            if name in assigned:
                # На другом пути имя было присвоено — значение непрозрачно.
                continue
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
            "entry_facts": entry_facts,
            "inv_posts": inv_posts,
            "exit_form": exit_form,
        })
        # Выходной факт доступен последующему коду этого пути.
        self.ctx.facts.append(exit_form)

    def _walk_for(self, st) -> None:
        """`for i in a..b [invariant I]` → проверяемый while (B31).

        Диапазон включительный, границы вычисляются один раз (снимки в
        служебные имена), счётчик — локальная переменная с шагом 1.
        Без явного инварианта берётся авто-инвариант `i >= a` (звук:
        старт `i = a`, шаг +1 его сохраняет).
        """
        if isinstance(st.iterable, Range):
            self._walk_for_range(st)
        else:
            # B32.2: for x in xs — обход по индексам.
            self._walk_for_vec(st)

    def _walk_for_range(self, st) -> None:
        """Диапазонный for: `for i in a..b`."""
        lin = _Lin(self.post, self.params, self.ctx)
        start = lin.lin(st.iterable.start)
        end = lin.lin(st.iterable.end)
        if start.is_const() and end.is_const() and start.const > end.const:
            # Пустой постоянный диапазон: тело недостижимо. Границы уже
            # вычислены — вызовы в них получили свои обязательства.
            return
        self.for_count += 1
        tag = self.for_count
        start_name = f"for${tag}$start"
        end_name = f"for${tag}$end"
        missing = object()
        saved_val = self.post.get(st.var, missing)
        saved_ty = self.types.get(st.var, missing)
        self.post[start_name] = start
        self.post[end_name] = end
        self.post[st.var] = start
        self.types[st.var] = st.var_ty
        cond = BinOp("<=", Name(st.var), Name(end_name))
        step = Assign(st.var, BinOp("+", Name(st.var), Literal(1)))
        invariant = st.invariant
        if invariant is None:
            # Авто-инвариант: нижняя граница счётчика. Постоянный старт
            # даёт конкретное `i >= C` (иначе снимок `$start` не связан с
            # известными фактами на шаге — сохранность даст, пользы мало).
            if start.is_const() and start.const.denominator == 1:
                invariant = BinOp(">=", Name(st.var),
                                  Literal(int(start.const)))
            else:
                invariant = BinOp(">=", Name(st.var), Name(start_name))
        try:
            self._walk_while(
                While(cond, invariant, list(st.body) + [step]))
        finally:
            # Служебные имена и переменная цикла локальны для for.
            for name in (start_name, end_name, st.var):
                self.post.pop(name, None)
                self.types.pop(name, None)
            if saved_val is not missing:
                self.post[st.var] = saved_val
            if saved_ty is not missing:
                self.types[st.var] = saved_ty

    def _walk_for_vec(self, st) -> None:
        """`for x in xs { body }` → обход по индексам (B32.2).

        Десугаринг:
            i := 0
            while i < len(xs) invariant 0 <= i <= len(xs) {
                // x — символ element xs[i] (атом, не вычисляемый)
                body
                i := i + 1
            }
            // на выходе: i = len(xs)

        Индекс `i` — служебная переменная цикла; `x` — переменная тела,
        которая интерпретируется как элемент вектора при использовании.
        Для упрощения пока используем непрозрачный атом для `x`.
        """
        # Получаем значение вектора.
        vec_val = self._value(st.iterable)
        if not isinstance(vec_val, _Vec):
            raise UnsupportedError("for по не-вектору не верифицируется")

        self.for_count += 1
        tag = self.for_count
        idx_name = f"for${tag}$i"
        len_name = f"for${tag}$len"
        vec_len = vec_val.length

        missing = object()
        saved_val = self.post.get(st.var, missing)
        saved_ty = self.types.get(st.var, missing)

        # Инициализация: i := 0.
        self.post[idx_name] = Lin.const(0)
        self.post[len_name] = vec_len
        # x — непрозрачный атом (элемент вектора, не вычисляемый явно).
        x_atom = Lin.var(f"elem${vec_val.ref}$?")
        self.post[st.var] = x_atom
        self.types[st.var] = st.var_ty

        # Условие: i < len.
        cond = BinOp("<", Name(idx_name), Name(len_name))

        # Авто-инвариант: i >= 0 (старт i=0, шаг +1 сохраняет).
        invariant = BinOp(">=", Name(idx_name), Literal(0))

        # Тело: body; i := i + 1.
        step = Assign(idx_name, BinOp("+", Name(idx_name), Literal(1)))
        full_body = list(st.body) + [step]

        try:
            self._walk_while(While(cond, invariant, full_body))
        finally:
            # Восстанавливаем переменную цикла.
            if saved_val is not missing:
                self.post[st.var] = saved_val
            if saved_ty is not missing:
                self.types[st.var] = saved_ty

    def _walk_step_block(self, stmts, path, base_facts):
        """Развернуть один виток тела цикла в пути исполнения (B26).

        Путь — dict:
            {"env": значения имён, "conds": условия ветвей этого пути,
             "assigned": присвоенные имена, "declared": объявленные в теле,
             "facts": факты вызовов, случившихся на этом пути}.

        `If` разветвляет путь: в then добавляется cond, в else — ¬cond.
        Факты каждого пути — `base_facts + conds + facts`, поэтому
        обязательства вызовов и сохранность инварианта видят условие и
        индуктивные допущения своей ветви.
        """
        paths = [path]
        for idx, st in enumerate(stmts):
            rest = stmts[idx + 1:]
            if (isinstance(st, (Let, Assign))
                    and isinstance(st.value, MatchExpr)):
                results = []
                for p in paths:
                    results.extend(self._walk_step_match_binding(
                        st, rest, p, base_facts))
                return results
            if isinstance(st, ExprStmt) and isinstance(st.expr, MatchExpr):
                results = []
                for p in paths:
                    results.extend(self._walk_step_match_stmt(
                        st, rest, p, base_facts))
                return results
            new_paths = []
            for p in paths:
                new_paths.extend(
                    self._walk_step_stmt(st, p, base_facts))
            paths = new_paths
            if len(paths) > self.max_paths:
                raise UnsupportedError("слишком много ветвей исполнения")
        return paths

    def _step_match_paths(self, expr, path, base_facts):
        """Пути одного match внутри витка: (значение, env, факты-пути).

        `path["facts"]` — только добавочные факты пути; абсолютные гипотезы
        для `_eval_expr_paths` — base + conds + facts. Возвращаем дельту
        фактов, чтобы вызывающий продолжил виток в тех же обозначениях.
        """
        base = base_facts + path["conds"] + path["facts"]
        results = []
        for val, env, facts in self._eval_expr_paths(
                expr, dict(path["env"]), base):
            extra = list(path["facts"]) + list(facts[len(base):])
            results.append((val, dict(env), extra))
        return results

    def _walk_step_match_binding(self, st, rest, path, base_facts):
        results = []
        for val, _arm_env, extra in self._step_match_paths(
                st.value, path, base_facts):
            # Окружение — исходное: payload-имена ветви локальны.
            np = {
                "env": dict(path["env"]),
                "conds": list(path["conds"]),
                "assigned": set(path["assigned"]),
                "declared": dict(path["declared"]),
                "facts": extra,
            }
            if isinstance(st, Let):
                if st.name not in np["declared"]:
                    np["declared"][st.name] = np["env"].get(st.name)
            else:
                np["assigned"].add(st.name)
            np["env"][st.name] = val
            results.extend(self._walk_step_block(rest, np, base_facts))
        return results

    def _walk_step_match_stmt(self, st, rest, path, base_facts):
        results = []
        for _val, _arm_env, extra in self._step_match_paths(
                st.expr, path, base_facts):
            np = {
                "env": dict(path["env"]),
                "conds": list(path["conds"]),
                "assigned": set(path["assigned"]),
                "declared": dict(path["declared"]),
                "facts": extra,
            }
            results.extend(self._walk_step_block(rest, np, base_facts))
        return results

    def _walk_step_stmt(self, st, path, base_facts):
        env = path["env"]
        self.ctx.facts = base_facts + path["conds"] + path["facts"]
        before = len(self.ctx.facts)

        def keep_path_facts():
            path["facts"].extend(self.ctx.facts[before:])

        if isinstance(st, Let):
            if st.name not in path["declared"]:
                path["declared"][st.name] = env.get(st.name)
            env[st.name] = self._scalar_in(st.value, env)
            keep_path_facts()
            return [path]
        if isinstance(st, Assign):
            path["assigned"].add(st.name)
            env[st.name] = self._scalar_in(st.value, env)
            keep_path_facts()
            return [path]
        if isinstance(st, If):
            cond = self._boolean(st.cond, env)
            # Факты вызовов в условии верны на обоих путях.
            cond_facts = self.ctx.facts[before:]
            then_path = {
                "env": dict(env),
                "conds": path["conds"] + [cond],
                "assigned": set(path["assigned"]),
                "declared": dict(path["declared"]),
                "facts": path["facts"] + cond_facts,
            }
            else_path = {
                "env": dict(env),
                "conds": path["conds"] + [negate(cond)],
                "assigned": set(path["assigned"]),
                "declared": dict(path["declared"]),
                "facts": path["facts"] + cond_facts,
            }
            return (self._walk_step_block(
                        st.then_branch, then_path, base_facts)
                    + self._walk_step_block(
                        st.else_branch, else_path, base_facts))
        if isinstance(st, While):
            raise UnsupportedError("вложенные циклы не верифицируются")
        if isinstance(st, For):
            raise UnsupportedError("for не верифицируется")
        if isinstance(st, Return):
            raise UnsupportedError(
                "return внутри цикла не верифицируется")
        if isinstance(st, FieldAssign):
            raise UnsupportedError(
                "присваивание полю в цикле не верифицируется")
        if isinstance(st, ExprStmt):
            self._walk_calls(st.expr, env)
            keep_path_facts()
            return [path]
        raise UnsupportedError(
            f"конструкция не верифицируется: {type(st).__name__}")

    # --- формулы ----------------------------------------------------------

    def _value(self, expr):
        return _Lin(self.post, self.params, self.ctx).value(expr)

    def _scalar_in(self, expr, env) -> Lin:
        """Значение в env, обязанное быть линейным (состояние цикла)."""
        val = _Lin(env, self.params, self.ctx, self.types).value(expr)
        if isinstance(val, _Struct):
            raise UnsupportedError("запись в цикле не верифицируется")
        if isinstance(val, _Opaque):
            raise UnsupportedError("лямбда в цикле не верифицируется")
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
    Рекурсивная функция (цикл в графе вызовов) без аннотации `measure` —
    тоже вне фрагмента: предполагать её контракт при проверке тела циклично
    и незвучно. С `measure` — индукционная рамка (B21/B22): вызовы функций
    группы (само-рекурсивные и взаимные) законны при строго убывающей мере,
    неотрицательность меры — отдельная FM-цель.
    """
    name = getattr(fn, "name", None)
    measure = getattr(fn, "measure", None)
    reason = _induction_reason(module, fn)
    if reason is not None:
        raise UnsupportedError(reason)

    # Если measure не задана, но рекурсивная — пробуем вывести автоматически
    if measure is None and name in _cyclic_functions(module):
        inferred = _infer_measure(module, fn)
        if inferred is not None:
            measure = inferred

    # Рамка индукции — только для функций цикла с measure (само-рекурсия или
    # SCC-группа с общей мерой); measure у не-рекурсивных функций игнорируется
    # (аннотация убывания).
    inductive = name in _cyclic_functions(module) and measure is not None
    group = _recursion_partners(module, name) if inductive else None
    # B37: предикаты из трейтов — как гипотезы для верификатора
    extra = _trait_predicate_contracts(module)
    contracts = _module_contracts(module, extra)
    structs = _module_structs(module)
    enums = _module_enums(module)
    # B37: предикаты из трейтов — как гипотезы для верификатора
    trait_preds = _trait_predicates(module)
    params = _bind_params(fn, structs)
    # Вызовы в requires самой функции — вне фрагмента (пустые контракты),
    # но типы записей для доступа к полям доступны.
    req_ctx = _CallContext({}, structs, enums)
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
    # Аксиомы деления/остатка, встреченных в requires/инвариантах параметров.
    hyps.extend(req_ctx.facts)
    # B37: предикаты из трейтов — добавляем инварианты типов с трейтами
    for p in fn.params:
        type_name = getattr(p.ty, "name", None)
        if type_name is None or type_name not in trait_preds:
            continue
        decl = structs.get(type_name)
        if decl is None:
            continue
        env = params[p.name].fields
        for pred_name, pred_body in trait_preds[type_name]:
            try:
                hyps.append(_Bool(_Lin(env, env, req_ctx)).boolean(pred_body))
            except UnsupportedError:
                continue
    ctx = _CallContext(contracts, structs, enums)
    ctx.facts = list(hyps)
    if inductive:
        # Рамка индукции (B21/B22/B24): measure-аннотация и цель
        # неотрицательности каждой компоненты — отдельные FM-цели среди
        # обязательств. Рамка действует для всей группы: вызовы внутри SCC
        # законны при лексикографически убывающей общей мере.
        ctx.inductive_group = group
        ctx.inductive_measure = measure
        ctx.inductive_params = params
        parser = _Lin(params, params, ctx)
        for comp in measure:
            goal = cmp_formula(">=", parser.lin(comp), Lin.const(0))
            ctx.obligations.append(
                (list(hyps), goal, "неотрицательность меры"))
    walker = _BodyWalker(params, ctx,
                         {p.name: p.ty for p in fn.params})
    walker.walk(fn.body)
    return {"hyps": hyps, "walker": walker, "fn": fn, "ctx": ctx}


def verify_function(module, fn) -> ProofResult:
    """Проверить обязательства `requires` / `ensures` функции `fn`.

    Возвращает `ProofResult`; при недоказуемости или выходе за
    разрешимый фрагмент — `proven=False` с честной причиной.
    """
    name = getattr(fn, "name", "?")
    span = tuple(getattr(fn, "span", ()) or ())
    reason = _induction_reason(module, fn)
    if reason is not None:
        # Структурированная ошибка для рекурсии без measure
        error = VerificationError.recursion_without_measure(
            fn_name=name,
            call_site=reason,
            suggested_measure=None
        )
        return ProofResult(name, False, error.format(), span)
    try:
        obl = obligation_of(fn, module)
        walker = obl["walker"]
        ctx = obl["ctx"]
        # Инварианты циклов: инициализация под фактами входа в цикл и
        # сохранность I ∧ cond ⇒ I′ (I′ — подстановка одного витка).
        for inv in walker.invariants:
            entry_facts = inv["entry_facts"]
            entry = _subst_formula(inv["inv"], inv["entry_env"])
            if not prove(entry_facts, entry):
                error = VerificationError(
                    fn_name=name,
                    error_type="invariant",
                    message="инициализация инварианта не доказана",
                    context={"invariant": str(inv["inv"])},
                    suggestion="проверьте начальное состояние цикла"
                )
                return ProofResult(name, False, error.format(), span)
            # Сохранность — отдельная цель на каждый путь витка (B26):
            # условия ветвей и факты вызовов этого пути входят в гипотезы.
            for inv_post, path_conds, path_facts in inv["inv_posts"]:
                if not prove(entry_facts + [inv["inv"], inv["cond"]]
                             + path_conds + path_facts, inv_post):
                    error = VerificationError(
                        fn_name=name,
                        error_type="invariant",
                        message="сохранность инварианта не доказана",
                        context={"invariant": str(inv["inv"])},
                        suggestion="проверьте, что тело цикла сохраняет инвариант"
                    )
                    return ProofResult(name, False, error.format(), span)
        # Цели ensures — по каждому пути исполнения. Вычисляем все цели
        # до проверки обязательств: вызовы внутри ensures регистрируют
        # обязательства (их requires нельзя пропустить — иначе незвучно).
        if not walker.outcomes:
            raise UnsupportedError("у функции нет путей исполнения")
        pending = []
        for out in walker.outcomes:
            saved = ctx.facts
            ctx.facts = out.facts
            try:
                post_env = dict(out.env)
                post_env["result"] = out.ret  # None, если return нет
                goals = [_Bool(_Lin(post_env, walker.params, ctx)).boolean(e)
                         for e in obl["fn"].ensures]
            finally:
                ctx.facts = saved
            pending.append((out, goals))
        # Обязательства вызовов и конструкторов (включая вызовы в ensures):
        # снимки фактов на момент вызова.
        for snapshot, goal, label in ctx.obligations:
            if not prove(snapshot, goal):
                error = VerificationError(
                    fn_name=name,
                    error_type="call_obligation",
                    message=f"{label} не доказано",
                    context={"obligation": label},
                    suggestion="проверьте предусловия вызываемой функции"
                )
                return ProofResult(name, False, error.format(), span)
        for out, goals in pending:
            for g in goals:
                if not prove(out.facts, g):
                    error = VerificationError(
                        fn_name=name,
                        error_type="unproven",
                        message="обязательство ensures не доказано",
                        context={"goal": str(g)},
                        suggestion="проверьте, что тело функции выполняет постусловие"
                    )
                    return ProofResult(name, False, error.format(), span)
    except UnsupportedError as e:
        error = VerificationError(
            fn_name=name,
            error_type="unsupported",
            message=f"вне разрешимого фрагмента: {e}",
            context={"error": str(e)},
            suggestion="проверьте, используете ли разрешимые операции"
        )
        return ProofResult(name, False, error.format(), span)
    return ProofResult(name, True, "requires => ensures", span)


def verify_module(module) -> List[ProofResult]:
    """Проверить обязательства всех функций модуля."""
    results = []
    for decl in module.decls:
        if isinstance(decl, Function):
            results.append(verify_function(module, decl))
    return results


def verify_module_detailed(module) -> List[tuple]:
    """Проверить обязательства всех функций модуля с детальными ошибками.
    
    Возвращает список (fn_name, ProofResult, VerificationError|None).
    Для непройденных функций содержит структурированную ошибку.
    """
    results = []
    for decl in module.decls:
        if isinstance(decl, Function):
            proof = verify_function(module, decl)
            error = None
            if not proof.proven:
                # Пытаемся извлечь структурированную ошибку
                error = _extract_structured_error(decl, proof)
            results.append((decl.name, proof, error))
    return results


def _extract_structured_error(fn, proof: ProofResult):
    """Извлечь структурированную ошибку из ProofResult."""
    from anastasia.verifier import VerificationError
    
    # Рекурсия без measure
    if "рекурсивная" in proof.obligation and "measure" in proof.obligation:
        return VerificationError.recursion_without_measure(
            fn_name=fn.name,
            call_site=proof.obligation,
            suggested_measure=None  # TODO: попытаться вывести
        )
    
    # Деление на переменную
    if "деление" in proof.obligation and "переменную" in proof.obligation:
        # Извлекаем делитель из сообщения
        import re
        match = re.search(r'деление на (.+?) вне фрагмента', proof.obligation)
        divisor = match.group(1) if match else "?"
        return VerificationError.division_by_variable(
            fn_name=fn.name,
            divisor=divisor
        )
    
    # Нелинейная операция
    if "нелинейное" in proof.obligation or "нелинейное умножение" in proof.obligation:
        return VerificationError.nonlinear_operation(
            fn_name=fn.name,
            expression=proof.obligation,
            operation="нелинейное умножение"
        )
    
    # Общий случай
    return VerificationError(
        fn_name=fn.name,
        error_type="unproven",
        message=proof.obligation,
        context={},
        suggestion=None
    )
