"""Доказательственный верификатор смысловых предикатов (слой 3, docs/05 §6).

Проверяет обязательства `requires` / `ensures` / инварианты циклов
статически, на разрешимом фрагменте: линейная арифметика целых с булевыми
связками (`and`, `or`, `not`, сравнения). Метод — приведение к КНФ и метод
Фурье (Fourier–Motzkin) над ℚ:

*unsat* над ℚ ⇒ unsat над ℤ ⇒ обязательство доказано (`proven`);
иначе — честный `unknown` (верификатор звукен, но не полон).

Смысл для модели «ИИ пишет код»: обязательство ловится машиной до ревью,
а не «на глаз» и не продакшн-инцидентом.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import List, Optional, Tuple

from .ast import BinOp, Literal, Name, Paren, UnaryOp


# ---------------------------------------------------------------------------
# Исключения и линейные формы
# ---------------------------------------------------------------------------

class ProverError(Exception):
    """Базовая ошибка верификатора."""


class UnsupportedError(ProverError):
    """Выражение вне разрешимого фрагмента — обязательство непроверяемо."""


@dataclass(frozen=True)
class Lin:
    """Линейная форма: сумма c_i * x_i + c0 над ℚ."""

    coeffs: Tuple[Tuple[str, Fraction], ...]  # отсортированы по имени, ненулевые
    const: Fraction

    @staticmethod
    def zero() -> "Lin":
        return Lin((), Fraction(0))

    @staticmethod
    def var(name: str) -> "Lin":
        return Lin(((name, Fraction(1)),), Fraction(0))

    @staticmethod
    def const(value: int) -> "Lin":
        return Lin((), Fraction(value))

    def is_const(self) -> bool:
        return not self.coeffs

    def scaled(self, k: Fraction) -> "Lin":
        return Lin(
            tuple((v, c * k) for v, c in self.coeffs if c * k != 0),
            self.const * k,
        )

    def negated(self) -> "Lin":
        return self.scaled(Fraction(-1))

    def added(self, other: "Lin") -> "Lin":
        merged: dict = {}
        for v, c in self.coeffs:
            merged[v] = merged.get(v, Fraction(0)) + c
        for v, c in other.coeffs:
            merged[v] = merged.get(v, Fraction(0)) + c
        merged = {v: c for v, c in merged.items() if c != 0}
        return Lin(tuple(sorted(merged.items())), self.const + other.const)

    def subtracted(self, other: "Lin") -> "Lin":
        return self.added(other.negated())

    def __str__(self) -> str:
        parts = []
        for v, c in self.coeffs:
            cs = " + " if c > 0 and parts else (" - " if c < 0 and parts else "")
            parts.append(f"{cs}{c} * {v}")
        if self.const != 0 or not parts:
            cs = " + " if self.const > 0 and parts else (
                " - " if self.const < 0 and parts else "")
            parts.append(f"{cs}{self.const}")
        return "".join(parts)


# ---------------------------------------------------------------------------
# Парсинг линейных форм из AST
# ---------------------------------------------------------------------------

def parse_lin(expr) -> Lin:
    """Выражение -> линейная форма над ℚ.

    Поддерживаются: имя, целочисленный литерал, скобки, унарный минус,
    сложение/вычитание, умножение на константу. Всё остальное —
    `UnsupportedError`: верификатор звукен, но не полон.
    """
    if isinstance(expr, Paren):
        return parse_lin(expr.inner)
    if isinstance(expr, Literal):
        v = expr.value
        if isinstance(v, bool) or not isinstance(v, int):
            raise UnsupportedError(f"не линейный литерал: {expr!r}")
        return Lin.const(v)
    if isinstance(expr, Name):
        return Lin.var(expr.name)
    if isinstance(expr, UnaryOp):
        if expr.op == "-":
            return parse_lin(expr.operand).negated()
        raise UnsupportedError(f"не линейная унарная операция: {expr.op!r}")
    if isinstance(expr, BinOp):
        left = parse_lin(expr.left)
        right = parse_lin(expr.right)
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


# ---------------------------------------------------------------------------
# Булевы формулы поверх атомов
# ---------------------------------------------------------------------------

class Formula:
    """Булева формула: атом-сравнение, конъюнкция, дизъюнкция, отрицание."""

    __slots__ = ("tag", "args", "op", "left", "right")

    def __init__(self, tag: str, args=(), op: str = "",
                 left: Optional[Lin] = None,
                 right: Optional[Lin] = None):
        self.tag = tag
        self.args = tuple(args)
        self.op = op
        self.left = left
        self.right = right

    def __repr__(self) -> str:
        if self.tag == "cmp":
            return f"({self.left} {self.op} {self.right})"
        if self.tag in ("not", "and", "or"):
            inner = ", ".join(repr(a) for a in self.args)
            return f"({self.tag} {inner})"
        return f"({self.tag})"


def cmp_formula(op: str, left: Lin, right: Lin) -> Formula:
    return Formula("cmp", op=op, left=left, right=right)


def negate(f: Formula) -> Formula:
    """Отрицание формулы в ННФ: отрицание поднимается до атомов."""
    if f.tag == "true":
        return Formula("false")
    if f.tag == "false":
        return Formula("true")
    if f.tag == "cmp":
        flip = {"<": ">=", "<=": ">", ">": "<=",
                ">=": "<", "==": "!=", "!=": "=="}[f.op]
        return Formula("cmp", op=flip, left=f.left, right=f.right)
    if f.tag == "not":
        return f.args[0]
    if f.tag == "and":
        return Formula("or", [negate(a) for a in f.args])
    if f.tag == "or":
        return Formula("and", [negate(a) for a in f.args])
    raise UnsupportedError(f"нельзя отрицать: {f!r}")


def parse_formula(expr) -> Formula:
    """Выражение -> булева формула.

    Поддерживаются `and`/`or`/`not`, булевые литералы и сравнения линейных
    форм. Атом — всегда сравнение линейных форм (тип проверяет чекер типов
    до верификатора).
    """
    kind = type(expr).__name__
    if kind == "Paren":
        return parse_formula(expr.inner)
    if kind == "Literal":
        if isinstance(expr.value, bool):
            return Formula("true" if expr.value else "false")
        raise UnsupportedError(f"не булевый литерал: {expr!r}")
    if kind == "UnaryOp":
        if expr.op in ("!", "not"):
            return negate(parse_formula(expr.operand))
        raise UnsupportedError(f"не булевая унарная операция: {expr.op!r}")
    if kind == "BinOp":
        op = expr.op
        if op in ("and", "or"):
            return Formula(op, [parse_formula(expr.left),
                                parse_formula(expr.right)])
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return cmp_formula(op, parse_lin(expr.left), parse_lin(expr.right))
        raise UnsupportedError(f"не булева операция: {op!r}")
    raise UnsupportedError(f"выражение вне булева фрагмента: {expr!r}")


# ---------------------------------------------------------------------------
# ННФ и ДНФ
# ---------------------------------------------------------------------------

def to_nnf(f: Formula) -> Formula:
    """Формула в отрицательно-нормальной форме (отрицание только на атомах)."""
    if f.tag == "not":
        return negate(f.args[0])
    if f.tag == "and":
        return Formula("and", [to_nnf(a) for a in f.args])
    if f.tag == "or":
        return Formula("or", [to_nnf(a) for a in f.args])
    return f


def to_dnf(f: Formula, limit: int = 64) -> List[List[Formula]]:
    """Формула в ДНФ: список конъюнкций литералов.

    Каждая конъюнкция проверяется независимо: формула выполнима,
    если выполнима хотя бы одна из них.
    """
    if f.tag == "cmp":
        return [[f]]
    if f.tag == "true":
        return [[]]      # тавтология: ни одного ограничения
    if f.tag == "false":
        return []        # противоречие: ни одной выполнимой ветви
    if f.tag == "not":
        return to_dnf(negate(f.args[0]), limit)
    if f.tag == "and":
        result: List[List[Formula]] = [[]]
        for a in f.args:
            merged = [r + c for r in result for c in to_dnf(a, limit)]
            if len(merged) > limit:
                raise UnsupportedError(
                    "формула слишком сложна для верификации")
            result = merged
        return result
    if f.tag == "or":
        result: List[List[Formula]] = []
        for a in f.args:
            result.extend(to_dnf(a, limit))
        if len(result) > limit:
            raise UnsupportedError(
                "формула слишком сложна для верификации")
        return result
    raise UnsupportedError(f"неизвестный узел формулы: {f!r}")


# ---------------------------------------------------------------------------
# Атом -> линейное неравенство; метод Фурье (Fourier–Motzkin) над ℚ
# ---------------------------------------------------------------------------

def atom_to_constraint(f: Formula) -> Tuple[dict, Fraction, str]:
    """Атом-сравнение -> (coeffs, const, sense).

    Смысл: Σ coeffs·x + const <sense> 0, sense ∈ {'lt', 'le', 'eq'}.
    Бюлевы литералы сюда не попадают (атом — всегда сравнение).
    """
    if f.tag != "cmp":
        raise UnsupportedError("ожидается атом-сравнение")
    diff = f.left.subtracted(f.right)
    sense = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge",
             "==": "eq", "!=": "ne"}[f.op]
    if sense in ("gt", "ge"):
        # a > b  <=>  b - a < 0 / <= 0
        neg = diff.negated()
        coeffs, const = neg.coeffs, neg.const
        sense = "lt" if sense == "gt" else "le"
    else:
        coeffs, const = diff.coeffs, diff.const
    return (dict(coeffs), const, sense)


def fm_sat(constraints: List[Tuple[dict, Fraction, str]]) -> bool:
    """True, если система линейных ограничений выполнима над ℚ.

    unsat над ℚ влечёт unsat над ℤ ⇒ sound-критерий «obligation proven».
    sat над ℚ — честный unknown (для ℤ может быть unsat).

    Алгоритм: последовательное исключение переменных методом Фурье.
    Для переменной x каждая граница x ≤ U / x ≥ L (U/L — аффинные
    выражения через остальные переменные) даёт верхнюю/нижнюю оценку;
    все пары (L, U) проверяются на совместимость L ≤ U и превращаются
    в новое ограничение без x.

    Строгие неравенства сводятся к нестрогим целочисленной поправкой
    (`a < b  <=>  a <= b - 1`), что корректно для фрагмента целых.
    `!=` без тождественного нуля выполнимо => вся система сатисфабельна.
    """
    # Разделение случаев для неравенств: a != 0  <=>  a < 0 ИЛИ a > 0.
    # Disequality расщепляется на две ветви; система unsat лишь когда
    # unsat обе (иначе — honest unknown).
    for i, (coeffs, const, sense) in enumerate(constraints):
        if sense == "ne":
            if not coeffs and const == 0:
                return False  # 0 != 0 — противоречие
            rest = [c for j, c in enumerate(constraints) if j != i]
            neg = {v: -c for v, c in coeffs.items()}
            return (fm_sat(rest + [(coeffs, const, "lt")]) or
                    fm_sat(rest + [(neg, -const, "lt")]))

    # Нормализация: всё к нестрогим неравенствам вида coeffs·x + const <= 0.
    work: List[Tuple[dict, Fraction]] = []
    for coeffs, const, sense in constraints:
        if sense == "eq":
            work.append((coeffs, const))
            work.append((_negate_coeffs(coeffs), -const))
        elif sense == "lt":
            work.append((coeffs, const + 1))  # a < b <=> a <= b - 1
        else:  # le
            work.append((coeffs, const))

    variables = sorted({v for c in work for v in c[0]})
    for x in variables:
        lows: List[Tuple[dict, Fraction]] = []   # x >= выражение
        highs: List[Tuple[dict, Fraction]] = []  # x <= выражение
        keep: List[Tuple[dict, Fraction]] = []
        for coeffs, const in work:
            a = coeffs.get(x, Fraction(0))
            if a == 0:
                keep.append((coeffs, const))
                continue
            rest = {v: c for v, c in coeffs.items() if v != x}
            # a*x + rest <= 0  =>  x <= -rest/a при a > 0
            #                    x >= -rest/a при a < 0
            bound = {v: -c / a for v, c in rest.items()}
            bconst = -const / a
            if a > 0:
                highs.append((bound, bconst))
            else:
                lows.append((bound, bconst))
        work = keep
        # Совместимость каждой пары lower/upper: L - U <= 0.
        for lb, lc in lows:
            for hb, hc in highs:
                diff = {v: lb.get(v, Fraction(0)) - hb.get(v, Fraction(0))
                        for v in set(lb) | set(hb)}
                diff = {v: c for v, c in diff.items() if c != 0}
                work.append((diff, lc - hc))
    # Все ограничения теперь без переменных.
    for coeffs, const in work:
        if coeffs:
            raise RuntimeError("верификатор: переменная не исключена")
        if const > 0:
            return False  # const <= 0 нарушено
    return True


def _negate_coeffs(coeffs: dict) -> dict:
    return {v: -c for v, c in coeffs.items()}


def prove(hypotheses: List[Formula], goal: Formula) -> bool:
    """Гипотезы ⊨ цель? True = доказано, False = unknown.

    Проверяется unsat(Γ ∧ ¬G): гипотезы и отрицание цели приводятся к ДНФ,
    каждая конъюнкция — система линейных неравенств, решаемая методом
    Фурье. Любая выполнимая конъюнкция ⇒ honest `unknown`.
    """
    conjuncts: List[List[Formula]] = [[]]
    for f in list(hypotheses) + [negate(to_nnf(goal))]:
        parts = to_dnf(to_nnf(f))
        conjuncts = [c + p for c in conjuncts for p in parts]
    for conj in conjuncts:
        if any(lit.tag == "false" for lit in conj):
            continue  # противоречие в ветви => unsat
        system = [atom_to_constraint(lit) for lit in conj
                  if lit.tag == "cmp"]
        if not fm_sat(system):
            continue  # эта ветвь unsat
        return False  # выполнимая ветвь ⇒ честный unknown
    return True


def formula(expr) -> Formula:
    """Удобная обёртка: выражение -> булева формула."""
    return parse_formula(expr)
