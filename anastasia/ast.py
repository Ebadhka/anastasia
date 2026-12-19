"""AST узлы языка Anastasia.

Дерево выражений/объявлений, которое строит парсер и которое потребляют
проверка типов, VM и кодогенератор. Узлы — неизменяемые dataclasses.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


# ---------------------------------------------------------------------------
# Типы (поверхность, как в 03-types-effects.md)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TypeRef:
    """Ссылка на тип: базовый, доменный или дженерик.

    name  — имя типа ("Int", "Money", "Vec", "Option", "Result", "Fn")
    args  — аргументы дженериков (пустой список для базовых)
    """
    name: str
    args: List["TypeRef"] = field(default_factory=list)

    def __str__(self) -> str:
        if not self.args:
            return self.name
        return f"{self.name}[{', '.join(str(a) for a in self.args)}]"


@dataclass(frozen=True)
class FnType:
    """Тип функции: параметры и возвращаемый тип."""
    params: List["TypeRef"] = field(default_factory=list)
    ret: "TypeRef" = None

    def __str__(self) -> str:
        params_str = ", ".join(str(p) for p in self.params)
        return f"Fn({params_str}) -> {self.ret}"


# ---------------------------------------------------------------------------
# Выражения
# ---------------------------------------------------------------------------
class Expr:
    """Базовый класс выражения.

    Не является dataclass, чтобы наследники могли свободно определять
    свои поля (включая обязательные после «необязательных»).
    """
    span: tuple = ()  # (line, col) — для диагностики

    def with_span(self, pos) -> "Expr":
        """Проставить позицию узла и вернуть его же (цепочки в парсере).

        `pos` — токен с атрибутами `line`/`col` (например, Token)
        или кортеж `(line, col)`.
        """
        if isinstance(pos, tuple):
            self.span = pos
        else:
            self.span = (pos.line, pos.col)
        return self

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.__dict__!r})"


@dataclass
class Import:
    module: str
    alias: Optional[str] = None
    # B58: selective re-export — список имён для импорта
    # `import m as a { double, add }` -> names=["double", "add"]
    # None — обычный import (все объявления)
    names: Optional[List[str]] = None
    span: tuple = ()  # (line, col) — позиция токена имени модуля


@dataclass
class Paren(Expr):
    inner: Expr


@dataclass
class StructField:
    """Поле доменного типа (объявление в теле `struct`)."""

    name: str
    ty: "TypeRef"


@dataclass
class Variant:
    """Вариант перечисления: имя + необязательные поля (типы)."""

    name: str
    fields: List["TypeRef"] = field(default_factory=list)


@dataclass
class EnumDecl:
    """Объявление перечисления на верхнем уровне модуля."""

    name: str
    variants: List[Variant] = field(default_factory=list)
    span: tuple = ()


@dataclass
class StructDecl:
    """Объявление доменного типа (записи с полями) на верхнем уровне."""

    name: str
    fields: List[StructField] = field(default_factory=list)
    # Необязательное выражение-инвариант (`invariant <expr>`): обязательство,
    # верное для любого корректного значения типа. Проверяется при каждом
    # создании значения (VM) и типизируется статически (тайпер).
    invariant: Optional[Expr] = None
    span: tuple = ()


@dataclass
class TraitDecl:
    """Объявление трейта (интерфейса) на верхнем уровне.

    Трейт — это именованный набор требований к типу:
    - предикаты (`predicate name(self, other)`)
    - инварианты (`invariant <expr>`)
    """

    name: str
    # Предикаты: [(имя, [аргументы], тело)]
    predicates: List[tuple] = field(default_factory=list)
    # Инвариант: необязательное выражение
    invariant: Optional[Expr] = None
    span: tuple = ()


@dataclass
class TraitImpl:
    """Реализация трейта для типа: `impl Trait for Type { ... }`."""

    trait_name: str
    type_name: str
    # Реализованные предикаты: [(имя, тело)]
    impls: List[tuple] = field(default_factory=list)
    span: tuple = ()


@dataclass
class StructLit(Expr):
    """Литерал доменного типа: `Name { field: value, ... }`."""

    name: str
    fields: List[tuple] = field(default_factory=list)  # [(имя поля, выражение)]


# ---------------------------------------------------------------------------
# Паттерны (match)
# ---------------------------------------------------------------------------
@dataclass
class Pattern:
    name: Optional[str] = None
    literal: object = None


@dataclass
class PatternName(Pattern):
    """Шаблон-имя: связывает значение с именем."""

    name: str = None


@dataclass
class PatternCall(Pattern):
    """Шаблон-вызов: конструктор с аргументами, например Some(x)."""

    name: str = None
    subs: List[Pattern] = field(default_factory=list)


@dataclass
class Literal(Expr):
    value: object
    ty: Optional[TypeRef] = None


@dataclass
class Name(Expr):
    name: str
    # span проставляется парсером (позиция токена имени)
    ty: Optional[TypeRef] = None


@dataclass
class Call(Expr):
    callee: Expr
    args: List[Expr] = field(default_factory=list)
    ty: Optional[TypeRef] = None


@dataclass
class Old(Expr):
    """`old(<expr>)` в постусловии: значение выражения до входа в функцию.

    Спецформа контрактов (docs/02-syntax.md §7, docs/04-contracts.md §2.2).
    Допустима только в `ensures`; VM захватывает значение при входе в
    функцию, Rust-бэкенд эмитит эквивалентный снимок в начале функции.
    """
    inner: Expr
    ty: Optional[TypeRef] = None


@dataclass
class BinOp(Expr):
    op: str          # + - * / == != < <= > >=
    left: Expr
    right: Expr
    ty: Optional[TypeRef] = None


@dataclass
class Range(Expr):
    """Выражение диапазона.

    `start..end` — включительный диапазон (решение по синтаксису:
    `1..5` содержит 1, 2, 3, 4, 5; пустой диапазон допустим и не даёт
    итераций). Поддерживается только для целых чисел.
    """
    start: Expr
    end: Expr
    ty: Optional[TypeRef] = None


@dataclass
class UnaryOp(Expr):
    op: str          # - !
    operand: Expr
    ty: Optional[TypeRef] = None


@dataclass
class MatchExpr(Expr):
    subject: Expr
    arms: List[tuple] = field(default_factory=list)  # [(pattern, body), ...]


@dataclass
class Lambda(Expr):
    """Анонимная функция (лямбда).

    params — список (имя, тип) параметров;
    ret_ty — возвращаемый тип (Optional, если выводится);
    body — тело лямбды (выражение или блок).
    """
    params: List[tuple] = field(default_factory=list)
    ret_ty: Optional["TypeRef"] = None
    body: Optional[Expr] = None


# ---------------------------------------------------------------------------
# Объявления и statements
# ---------------------------------------------------------------------------
@dataclass
class Let:
    name: str
    ty: TypeRef
    value: Expr
    mutable: bool = False  # True для var
    span: tuple = ()  # (line, col) — для диагностики


@dataclass
class Assign:
    name: str
    value: Expr
    span: tuple = ()


@dataclass
class Return(Expr):
    value: Optional[Expr] = None


@dataclass
class If:
    cond: Expr
    then_branch: List[object] = field(default_factory=list)
    else_branch: List[object] = field(default_factory=list)
    span: tuple = ()


@dataclass
class For:
    var: str
    var_ty: Optional[TypeRef]
    iterable: Expr
    body: List[object] = field(default_factory=list)
    # B31: необязательный инвариант `for i in a..b invariant I` — видит
    # переменную цикла и внешние имена; верификатор десугарирует диапазон
    # в while с этим инвариантом (без него — авто `i >= a`).
    invariant: Optional[Expr] = None
    span: tuple = ()


@dataclass
class While:
    cond: Expr
    invariant: Optional[Expr]
    body: List[object] = field(default_factory=list)
    span: tuple = ()


@dataclass
class ExprStmt:
    expr: Expr
    span: tuple = ()


@dataclass
class FieldAccess(Expr):
    obj: Expr
    field: str


@dataclass
class FieldAssign:
    """Присваивание полю записи: `obj.field = value`.

    Допускается только для привязки-корня (`obj` — имя): вложенные поля
    пока не поддерживаются, чтобы не пропустить проверку инварианта
    внешней записи.
    """

    target: FieldAccess
    value: Expr
    span: tuple = ()


@dataclass
class Index(Expr):
    """Индексация: obj[index] — элемент контейнера или символа строки."""
    obj: Expr
    index: Expr


@dataclass
class VecLit(Expr):
    """Литерал вектора: [a, b, c]. Пустой [] допустим."""
    items: List[Expr] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Топ-уровень
# ---------------------------------------------------------------------------
@dataclass
class Param:
    name: str
    ty: TypeRef


@dataclass
class CostAnnotation:
    """Аннотация сложности (B46): ``cost: time = O(n log n), space = O(n)``.

    Парсится, хранится, но не верифицируется — это документация и
    контракт для ИИ-генератора и ревьюера.
    """
    time: str = None  # Big-O строка, например "O(n log n)"
    space: str = None  # Big-O строка, например "O(n)"
    span: tuple = ()


@dataclass
class Await(Expr):
    """Выражение ожидания (B47): ``await expr``."""
    inner: Expr


@dataclass
class GenericParam:
    """Параметр дженерика: имя и необязательные ограничения.

    name — имя параметра типа ("T", "K", "V")
    bounds — необязательные ограничения через ":" (пока не проверяются)
    """
    name: str
    bounds: List["TypeRef"] = field(default_factory=list)


@dataclass
class Function:
    name: str
    params: List[Param] = field(default_factory=list)
    return_ty: Optional[TypeRef] = None
    effects: Optional[str] = None        # "Pure" / "IO" / ...
    requires: List[Expr] = field(default_factory=list)
    ensures: List[Expr] = field(default_factory=list)
    # Убывающая мера рекурсии (B21/B24): кортеж компонент, порядок —
    # лексикографический. Одна компонента — прежняя скалярная мера.
    measure: Optional[List[Expr]] = None
    # Аннотация сложности (B46).
    cost: Optional[CostAnnotation] = None
    # Асинхронность (B47): функция помечена `async`.
    is_async: bool = False
    # Дженерики функции (B48): ``func<T>(x: T) -> T``.
    type_params: List[GenericParam] = field(default_factory=list)
    body: List[object] = field(default_factory=list)
    span: tuple = ()                     # (line, col) — для диагностики


@dataclass
class Module:
    name: str = "main"
    imports: List[str] = field(default_factory=list)
    decls: List[object] = field(default_factory=list)