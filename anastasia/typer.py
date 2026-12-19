"""Статический тайп-чекер ядра языка Anastasia.

Однопроходная проверка AST, построенной парсером:
  • типы выражений;
  • совместимость объявлений let/var и присваиваний, мутабельность привязок
    (`let` и переменная цикла неизменяемы, `var` и параметры — изменяемы);
  • присваивание полю записи: тип поля берётся из объявления типа,
    менять поля можно только у изменяемой привязки;
  • типы возврата функций;
  • аргументы и арность вызовов функций;
  • `old(<expr>)` — только в ensures, типизируется в окружении без `result`;
  • `while` требует явный `invariant` (docs/02 §9);
  • секции `effects:` / `requires:` / `ensures:` обязательны (docs/02 §5);
    `requires: true` / `ensures: true` — канон для отсутствия ограничений.
    `require_sections=False` отключает только эту проверку и используется
    изолированными тестами других подсистем (CLI всегда строгий);
  • предикаты `requires:` / `ensures:` обязаны иметь тип Bool (docs/04 §2.1–2.2);
  • тип возврата обязателен: `-> Unit`, если функция ничего не возвращает
    (docs/02 §1); голый `return` допустим только при `-> Unit`;
  • система эффектов: множества эффектов композитны; множество эффектов
    вызываемой функции должно входить в множество эффектов окружающей
    функции (Pure — нейтральный элемент, разрешён всегда).

Результат — список Diagnostic (строка, столбец, сообщение).
Чекер не бросает исключений: все ошибки накапливаются.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .ast import (
    Module, Function, Param, Let, Assign, Return, If, For, While,
    ExprStmt, BinOp, UnaryOp, Range, Literal, Name, Call, FieldAccess,
    MatchExpr, Paren, TypeRef, PatternName, PatternCall, Index, VecLit,
    EnumDecl, StructDecl, StructLit, Old, FieldAssign, Lambda,
    TraitDecl, TraitImpl, Await,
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
#: Для функций высших порядков (map, filter, fold) используется
#: "Lambda" как плейсхолдер — проверка типов лямбд пока не реализована.
BUILTIN_SIGNATURES = {
    "ord": ([TypeUnion("Char", "Str")], TypeRef("Int")),
    "chr": ([TypeRef("Int")], TypeRef("Char")),
    "char_at": ([TypeRef("Str"), TypeRef("Int")], TypeRef("Str")),
    "len": ([TypeRef("Vec")], TypeRef("Int")),
    "map": ([TypeRef("Vec"), TypeRef("Lambda")], TypeRef("Vec")),
    "filter": ([TypeRef("Vec"), TypeRef("Lambda")], TypeRef("Vec")),
    "fold": ([TypeRef("Vec"), TypeRef("Any"), TypeRef("Lambda")], TypeRef("Any")),
}


def type_eq(a, b) -> bool:
    """Структурное равенство типов.

    None (неизвестный тип) совместим со всем — так доменные типы
    (Money, Address и т.п.) не ломают проверку до появления
    деклараций типов.

    Поддерживает `TypeRef` и `FnType`.
    """
    if a is None or b is None:
        return True
    # Сравнение FnType (только с FnType)
    from .ast import FnType
    if isinstance(a, FnType) or isinstance(b, FnType):
        if not (isinstance(a, FnType) and isinstance(b, FnType)):
            return False
        if len(a.params) != len(b.params):
            return False
        if not type_eq(a.ret, b.ret):
            return False
        return all(type_eq(x, y) for x, y in zip(a.params, b.params))
    # Сравнение TypeRef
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
    """Тип Python-значения → тип Anastasia."""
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
    warning: bool = False
    # Структурированный контекст ошибки (B49): пары «ключ: значение».
    # Формат одной строки не меняется — контекст доступен отдельным
    # полем и в JSON-диагностиках (см. diagnostics.py).
    detail: tuple = ()

    def format(self) -> str:
        return f"{self.line}:{self.col}: {self.message}"


@dataclass
class TypeError_:
    """Структурированная ошибка тайп-чекера для ИИ-потребителей (B49).

    Формат сообщений: **что найдено → почему → как исправить** —
    тот же принцип, что у `VerificationError` в верификаторе.
    """

    line: int
    col: int
    error_type: str   # "type_mismatch", "arity", "unknown_type", "not_callable"
    message: str      # «что найдено» — первая строка
    expected: str = None    # «почему» — ожидаемый тип/арность
    got: str = None         # фактический тип/арность
    context: dict = None    # доп. контекст (имя функции/привязки)
    suggestion: str = None  # «как исправить»
    example: str = None     # пример исправленного кода (B53)

    def detail(self) -> tuple:
        """Контекст как пары «ключ: значение» для Diagnostic.detail."""
        pairs = []
        if self.expected:
            pairs.append(("ожидалось", self.expected))
        if self.got:
            pairs.append(("получено", self.got))
        if self.context:
            pairs.extend(self.context.items())
        if self.suggestion:
            pairs.append(("решение", self.suggestion))
        if self.example:
            pairs.append(("пример", self.example))
        return tuple(pairs)

    def format(self) -> str:
        """Форматировать ошибку: что → почему → как исправить."""
        lines = [f"{self.line}:{self.col}: {self.message}"]
        for key, value in self.detail():
            lines.append(f"  {key}: {value}")
        return "\n".join(lines)

    @classmethod
    def type_mismatch(cls, line, col, expected, got,
                      context=None, suggestion=None):
        """Несовпадение типов.

        `message` — как раньше: «привязка 'x': Str не присваивается к Int».
        Контекст (ожидаемый/полученный тип, функция, подсказка) доступен
        отдельными полями — для ИИ-потребителей (B49).
        """
        ctx = context or {}
        name = ctx.get("привязка") or ctx.get("присваивание") \
               or ctx.get("поле")
        if name is not None:
            message = f"привязка '{name}': {got} не присваивается к {expected}"
        else:
            message = f"{got} не соответствует {expected}"
        # Автоматическая подсказка на основе типов
        if suggestion is None:
            suggestion = cls._auto_suggestion(expected, got, name)
        example = cls._auto_example(expected, got, name)
        return cls(
            line=line, col=col, error_type="type_mismatch",
            message=message,
            expected=expected, got=got, context=context,
            suggestion=suggestion,
            example=example,
        )

    @staticmethod
    def _auto_suggestion(expected: str, got: str, name: str = None) -> str:
        """Автоматическая подсказка исправления на основе типов."""
        # Числовые преобразования
        numeric = {"Int", "Decimal", "Bool"}
        if expected in numeric and got in numeric:
            return f"Добавьте явное преобразование: {expected}({got}) или измените тип переменной на {expected}"
        if got == "Str" and expected == "Int":
            return "Строку можно преобразовать в число: int(s) если s — корректное числовое значение"
        if got == "Int" and expected == "Str":
            return f"Число можно преобразовать в строку: str({got}) или используйте форматирование"
        # Символы и строки
        if got == "Char" and expected == "Str":
            return "Символ можно обернуть в строку: Str(c)"
        if got == "Str" and expected == "Char":
            return "Строку можно использовать как символ, если длина ровно 1"
        # Векторы
        if got == "Vec" and expected in numeric:
            return "Получен вектор, ожидается число. Используйте len(v) для получения длины"
        if got in numeric and expected == "Vec":
            return "Число нельзя преобразовать в вектор напрямую"
        # Option/Result
        if got == "Option" and expected != "Option":
            return "Получен Option<T>. Разверните через match или используйте unwrap()"
        if expected == "Option" and got != "Option":
            return f"Оберните значение в Some(): Some({got})"
        return None

    @staticmethod
    def _auto_example(expected: str, got: str, name: str = None) -> str:
        """Пример исправленного кода на основе типов."""
        n = name or "x"
        if expected == "Int" and got == "Str":
            return f"let {n}: Int = int({n});"
        if expected == "Str" and got == "Int":
            return f"let {n}: Str = str({n});"
        if expected == "Int" and got == "Decimal":
            return f"let {n}: Int = {n} as Int;"
        if expected == "Decimal" and got == "Int":
            return f"let {n}: Decimal = {n} as Decimal;"
        if expected == "Str" and got == "Char":
            return f"let {n}: Str = Str({n});"
        return None

    @classmethod
    def arity_mismatch(cls, line, col, expected, got, context=None):
        fn = (context or {}).get("функция")
        message = f"функция '{fn}': неверное число аргументов" if fn \
            else "неверное число аргументов"
        return cls(
            line=line, col=col, error_type="arity",
            message=message,
            expected=str(expected), got=str(got), context=context,
            suggestion=f"передайте {expected} аргумент(ов)",
        )

    @classmethod
    def type_mismatch_with_hint(cls, line, col, expected, got,
                                context=None):
        """Несовпадение типов с автоматической подсказкой."""
        ctx = context or {}
        # Подсказка зависит от типов
        if got in NUMERIC_TYPES and expected in NUMERIC_TYPES:
            hint = f"Используйте явное преобразование: {expected}({got})"
        elif got == "Str" and expected == "Char":
            hint = "Строку можно использовать как символ, если длина 1"
        elif got == "Char" and expected == "Str":
            hint = "Символ можно обернуть в строку: Str(c)"
        elif got in ("Vec",) and expected in NUMERIC_TYPES:
            hint = "Получен вектор, ожидается число"
        else:
            hint = None

        return cls(
            line=line, col=col, error_type="type_mismatch",
            message="тип не совпадает",
            expected=expected, got=got, context=ctx,
            suggestion=hint,
        )

    @classmethod
    def unknown_type(cls, line, col, name, context=None):
        return cls(
            line=line, col=col, error_type="unknown_type",
            message=f"неизвестный тип '{name}'",
            context=context,
            suggestion=f"объявите тип '{name}' или используйте один из: "
                       f"{', '.join(sorted(BASE_TYPE_NAMES))}",
        )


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
        # Структурированные ошибки (B49): для ИИ-потребителей с
        # контекстом «что → почему → как исправить».
        self.structured: List[TypeError_] = []
        # Имя функции → её объявление (для проверки вызовов).
        self.functions: dict = {}
        # Имена объявленных привязок текущей функции и использованных имён
        # (для предупреждения о неиспользуемых привязках).
        self._bound: list = []
        self._used: set = set()
        # Имя функции → нормализованное множество эффектов.
        self.effects: dict = {}
        # Множество эффектов текущей проверяемой функции (None — вне функции).
        self.current_effect: Optional[frozenset] = None
        # Объявленный тип возврата текущей функции (None — без `->`).
        self.current_return_ty: Optional[TypeRef] = None
        # Таблица объявленных типов: имя -> EnumDecl | StructDecl.
        self.types: dict = {}
        # Имя варианта -> (имя перечисления, Variant). Для юнит-вариантов
        # и конструкторов; Some/None/Ok/Err обрабатываются отдельно.
        self.variants: dict = {}
        # Трейты: имя -> TraitDecl
        self.traits: dict = {}
        # Имплементации трейтов: (trait_name, type_name) -> TraitImpl
        self.trait_impls: dict = {}
        # Имя привязки -> можно ли ей присваивать: `var` и параметры —
        # можно, `let` и переменная цикла — нельзя (docs/02 §10).
        self._mut: Dict[str, bool] = {}
        # Контекст проверки предикатов: `old(...)` допустим только в ensures.
        self._in_ensures = False
        self._in_old = False

    # -- внешний интерфейс --------------------------------------------------

    def check_module(self, module: Module,
                     require_sections: bool = True) -> List[Diagnostic]:
        # Проход 1: собираем сигнатуры функций и объявления типов.
        for decl in module.decls:
            if isinstance(decl, Function):
                if decl.name in self.functions:
                    self._error(decl.span,
                                f"функция '{decl.name}' уже определена")
                self.functions[decl.name] = decl
                self.effects[decl.name] = self._norm_effect(decl.effects)
                self._check_effect_declaration(decl)
                if require_sections:
                    self._check_section_presence(decl)
                self._check_return_type(decl)
            elif isinstance(decl, EnumDecl):
                if decl.name in self.types:
                    self._error(decl.span,
                                f"тип '{decl.name}' уже определён")
                self.types[decl.name] = decl
                for variant in decl.variants:
                    if variant.name in self.variants:
                        self._error(decl.span,
                                    f"вариант '{variant.name}' уже определён")
                    self.variants[variant.name] = (decl.name, variant)
            elif isinstance(decl, StructDecl):
                if decl.name in self.types:
                    self._error(decl.span,
                                f"тип '{decl.name}' уже определён")
                self.types[decl.name] = decl
            elif isinstance(decl, TraitDecl):
                if decl.name in self.traits:
                    self._error(decl.span,
                                f"трейт '{decl.name}' уже определён")
                self.traits[decl.name] = decl
                # Предикаты трейта регистрируем как функции
                for pred_name, pred_params, _pred_body in decl.predicates:
                    if pred_name not in self.functions:
                        # Создаём фиктивную функцию для проверки вызовов
                        pred_fn = Function(
                            name=pred_name,
                            params=[Param(p, None) for p in pred_params],
                            return_ty=TypeRef("Bool"),
                            effects=None,
                            requires=[],
                            ensures=[],
                            body=[],
                            span=decl.span,
                        )
                        self.functions[pred_name] = pred_fn
                        self.effects[pred_name] = frozenset()
            elif isinstance(decl, TraitImpl):
                key = (decl.trait_name, decl.type_name)
                if key in self.trait_impls:
                    self._error(decl.span,
                                f"имплементация трейта '{decl.trait_name}' "
                                f"для типа '{decl.type_name}' уже определена")
                self.trait_impls[key] = decl
        # Проход 1.5: проверка имплементаций трейтов.
        for impl in module.decls:
            if isinstance(impl, TraitImpl):
                if impl.trait_name not in self.traits:
                    self._error(impl.span,
                                f"трейт '{impl.trait_name}' не определён")
                    continue
                if impl.type_name not in self.types and \
                        impl.type_name not in BASE_TYPE_NAMES:
                    self._error(impl.span,
                                f"тип '{impl.type_name}' не определён")
                    continue
                self._check_impl(impl)
        # Проход 1.6: инварианты объявленных типов. Выражение инварианта
        # вычисляется в окружении полей самого типа: каждое поле доступно
        # под своим именем с объявленным типом.
        for decl in module.decls:
            if isinstance(decl, StructDecl) and decl.invariant is not None:
                field_env: Dict[str, TypeRef] = {
                    f.name: f.ty for f in decl.fields
                }
                inv_t = self._check_expr(decl.invariant, field_env)
                self._check_bool(
                    inv_t, decl.invariant.span,
                    f"инвариант типа '{decl.name}'")
        # Проход 2: проверяем тела.
        for decl in module.decls:
            if isinstance(decl, Function):
                self.current_effect = self._norm_effect(decl.effects)
                self._check_function(decl)
                self.current_effect = None
                self.current_return_ty = None
        return self.diagnostics

    # -- функции -------------------------------------------------------------

    def _norm_effect(self, eff: Optional[str]) -> frozenset:
        """Нормализовать объявление эффектов в множество (нижний регистр).

        Поддерживает списки через запятую: ``"IO, State"`` → ``{"io",
        "state"}``. Пустое объявление означает ``Pure`` — чистота по
        умолчанию (docs/03, §5).
        """
        if not eff:
            return frozenset({"pure"})
        names = {name.strip().lower() for name in eff.split(",")}
        names.discard("")
        return frozenset(names or {"pure"})

    def _check_effect_declaration(self, fn: "Function") -> None:
        """Проверить объявление эффектов функции на неизвестные имена."""
        if not fn.effects:
            return
        # Множество эффектов — docs/03-types-effects.md, §5.1.
        known = {"pure", "io", "fallible", "concurrent", "state"}
        for raw in fn.effects.split(","):
            name = raw.strip()
            if name and name.lower() not in known:
                self._error(fn.span,
                            f"неизвестный эффект '{name}' в объявлении "
                            f"функции '{fn.name}'")

    def _check_impl(self, impl: "TraitImpl") -> None:
        """Проверить реализацию трейта для типа (`impl Trait for Type`).

        Полный конформ-чек:
        1. Все предикаты трейта должны быть реализованы (нет пропущенных).
        2. Нет лишних предикатов, которых нет в трейте.
        3. Арность и тела предикатов корректны.
        """
        trait = self.traits.get(impl.trait_name)
        if trait is None:
            # Уже проверено в pass 1.5; если не было, сообщаем.
            self._error(impl.span,
                        f"трейт '{impl.trait_name}' не определён")
            return

        # Все предикаты трейта должны быть реализованы.
        for pred_name, _params, _body in trait.predicates:
            if not any(p[0] == pred_name for p in impl.impls):
                self._error(
                    impl.span,
                    f"реализация трейта '{impl.trait_name}' для типа "
                    f"'{impl.type_name}': пропущен предикат '{pred_name}'")

        # Не должно быть лишних предикатов (не определённых в трейте).
        trait_pred_names = {p[0] for p in trait.predicates}
        for pred_name, _params, _body in impl.impls:
            if pred_name not in trait_pred_names:
                self._error(
                    impl.span,
                    f"реализация трейта '{impl.trait_name}' для типа "
                    f"'{impl.type_name}': предикат '{pred_name}' не "
                    f"определён в трейте")

        # Проверить арность и тела предикатов.
        for pred_name, impl_params, impl_body in impl.impls:
            trait_pred = None
            for t_name, t_params, _t_body in trait.predicates:
                if t_name == pred_name:
                    trait_pred = (t_name, t_params, _t_body)
                    break
            if trait_pred is None:
                continue  # Уже сообщено выше.

            if len(impl_params) != len(trait_pred[1]):
                self._error(
                    impl.span,
                    f"предикат '{pred_name}': арность {len(impl_params)}, "
                    f"ожидалось {len(trait_pred[1])}")
                continue

            # Связать параметры impl с типами.
            param_env: Dict[str, TypeRef] = {}
            for i, impl_p in enumerate(impl_params):
                if impl_p == "self" and i == 0:
                    param_env[impl_p] = TypeRef(impl.type_name)
                else:
                    param_env[impl_p] = TypeRef("Int")

            self._check_expr(impl_body, param_env)

    def _check_section_presence(self, fn: "Function") -> None:
        """Секции сигнатуры обязательны (docs/02-syntax.md §5).

        Пустой requires/ensures означает отсутствие секции: для «нет
        ограничений» канон — явный `requires: true` / `ensures: true`.
        """
        if fn.effects is None:
            self._error(fn.span,
                        f"функция '{fn.name}': обязательна секция effects:")
        if not fn.requires:
            self._error(fn.span,
                        f"функция '{fn.name}': обязательна секция requires:")
        if not fn.ensures:
            self._error(fn.span,
                        f"функция '{fn.name}': обязательна секция ensures:")

    def _check_return_type(self, fn: "Function") -> None:
        """Тип возврата пишется всегда (docs/02-syntax.md §1).

        Для функции без значения канон — явный `-> Unit`; отсутствие `->`
        не даёт машине увидеть намерение и запрещено.
        """
        if fn.return_ty is None:
            self._error(
                fn.span,
                f"функция '{fn.name}': обязателен тип возврата "
                f"(-> Unit, если значения нет)")

    def _check_function(self, fn: Function) -> None:
        # B48: дженерики функции объявляются как неизвестные типы,
        # чтобы их можно было использовать в параметрах и возврате.
        # Каждый дженерик — это непроверенный тип.
        env: Dict[str, TypeRef] = {p.name: p.ty for p in fn.params}
        for gp in fn.type_params:
            if gp.name not in env:
                env[gp.name] = TypeRef(gp.name)
        self.current_return_ty = fn.return_ty
        # B52: флаг асинхронности — await разрешён только внутри async
        old_async = getattr(self, '_in_async', False)
        self._in_async = fn.is_async
        # Параметры мутабельны: на этом держатся канонические циклы
        # (examples/lexer.anastasia), docs этого не запрещают.
        self._mut = {p.name: True for p in fn.params}
        self._in_ensures = False
        self._in_old = False
        # Неиспользуемые параметры не предупреждаем (часто легитимны);
        # предупреждаем только о неиспользуемых let-привязках.
        self._bound = []
        self._used = set()
        # Предикаты require/ensure проверяем как выражения: в окружении
        # параметры + `result` (тип неизвестен). `old(...)` допустим только
        # в ensures — там же проверяем его в окружении без `result`
        # (до входа в функцию результата ещё нет).
        pred_env = dict(env, result=None)
        for pred in fn.requires:
            self._check_bool(self._check_expr(pred, pred_env),
                             pred.span, "requires")
        self._in_ensures = True
        try:
            for pred in fn.ensures:
                self._check_bool(self._check_expr(pred, pred_env),
                                 pred.span, "ensures")
        finally:
            self._in_ensures = False
        try:
            for stmt in fn.body:
                self._check_stmt(stmt, env)
        finally:
            # Восстановить асинхронный флаг при выходе из функции
            self._in_async = old_async
        # Неиспользуемые привязки — предупреждение (см. docs/05).
        for name, span in self._bound:
            if name not in self._used:
                self._warn(span, f"привязка '{name}' не используется")

    def _check_generic_call(self, fn: "Function", expr_args: list) -> None:
        """B55: Проверка generic-вызова и типов в контрактах.

        Generic-функции не привязаны к конкретному типу: их контракты
        (requires/ensures) могут ссылаться на generic-параметры (T, K, V).
        Статическая проверка ограничивается согласованностью аргументов
        (её выполняет вызывающая сторона в _check_call); здесь проверяется,
        что generic-параметры функций-обёрток не дублируются.
        """
        seen = set()
        for gp in fn.type_params:
            if gp.name in seen:
                self._error(fn.span,
                            f"дублирующийся generic-параметр '{gp.name}' "
                            f"в функции '{fn.name}'")
            seen.add(gp.name)

    def _check_async_call(self, callee: "Function", args: list) -> None:
        """Проверить, что async-функция вызывается из async-контекста.
        
        Проверяет только тот факт, что вызов происходит из корректного контекста.
        Детальная проверка аргументов выполняется в общем коде проверки вызовов.
        """
        if callee.is_async and not getattr(self, '_in_async', False):
            self._error(callee.span,
                        f"async-функция '{callee.name}' не может вызываться "
                        f"из синхронного контекста. "
                        f"Добавьте await перед вызовом или оберните код "
                        f"в async-функцию.")

    # -- statements ----------------------------------------------------------

    def _check_stmt(self, stmt, env: Dict[str, TypeRef]) -> None:
        if isinstance(stmt, Let):
            val_t = self._check_expr(stmt.value, env)
            if not type_eq(val_t, stmt.ty):
                self._error_typed(stmt.span, TypeError_.type_mismatch(
                    *self._pos(stmt.span),
                    fmt_type(stmt.ty), fmt_type(val_t),
                    context={"привязка": stmt.name},
                    suggestion=f"используйте тип {fmt_type(stmt.ty)} "
                               f"или приведите значение",
                ))
            self._bound.append((stmt.name, stmt.span))
            # Сохраняем выведенный тип, а не аннотацию: для `let x = f(42)`
            # без аннотации stmt.ty равен None, и generic-вывод теряется.
            # Если аннотации нет — заполняем stmt.ty выведенным типом,
            # чтобы Rust-эмиттер (и другие потребители AST) видели тип.
            if stmt.ty is None and val_t is not None:
                stmt.ty = val_t
            env[stmt.name] = val_t if stmt.ty is None else stmt.ty
            # `let` — неизменяемая привязка, `var` — изменяемая (docs/02 §10).
            self._mut[stmt.name] = stmt.mutable
        elif isinstance(stmt, Assign):
            val_t = self._check_expr(stmt.value, env)
            if stmt.name not in env:
                self._error(stmt.span,
                            f"присваивание неизвестному имени '{stmt.name}'")
            elif not self._mut.get(stmt.name, True):
                self._error(
                    stmt.span,
                    f"присваивание неизменяемой привязке '{stmt.name}' "
                    f"(изменяемая привязка объявляется через var)")
            elif not type_eq(val_t, env[stmt.name]):
                self._error_typed(stmt.span, TypeError_.type_mismatch(
                    *self._pos(stmt.span),
                    fmt_type(env[stmt.name]), fmt_type(val_t),
                    context={"присваивание": stmt.name},
                    suggestion=f"используйте тип {fmt_type(env[stmt.name])}",
                ))
        elif isinstance(stmt, FieldAssign):
            # `obj.field = value`: тип поля известен из объявления типа;
            # изменять поля можно только у изменяемой привязки (`var` или
            # параметр), как и в Rust с `let mut`.
            val_t = self._check_expr(stmt.value, env)
            target_t = self._check_expr(stmt.target, env)
            if not type_eq(val_t, target_t):
                self._error_typed(stmt.span, TypeError_.type_mismatch(
                    *self._pos(stmt.span),
                    fmt_type(target_t), fmt_type(val_t),
                    context={"поле": stmt.target.field},
                    suggestion=f"используйте тип {fmt_type(target_t)}",
                ))
            root = stmt.target.obj
            if not isinstance(root, Name):
                self._error(stmt.span,
                            "присваивание вложенному полю не поддерживается")
            elif root.name in env and not self._mut.get(root.name, True):
                self._error(
                    stmt.span,
                    f"присваивание полю неизменяемой привязки "
                    f"'{root.name}' (изменяемая привязка объявляется "
                    f"через var)")
        elif isinstance(stmt, Return):
            if stmt.value is not None:
                val_t = self._check_expr(stmt.value, env)
                if not type_eq(val_t, self.current_return_ty):
                    self._error_typed(
                        stmt.span, TypeError_.type_mismatch(
                            *self._pos(stmt.span),
                            fmt_type(self.current_return_ty), fmt_type(val_t),
                            context={"return": "тип возврата"},
                            suggestion=f"используйте тип "
                                       f"{fmt_type(self.current_return_ty)}",
                        ))
            elif self.current_return_ty is not None \
                    and self.current_return_ty.name != "Unit":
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
            # Переменная цикла — неизменяемая привязка (в Rust `for x in`
            # тоже immutable): присваивание ей требует явного `var`-аккумулятора.
            # Тело for имеет собственную область (body_env), поэтому
            # объявления внутри не должны менять мутабельность внешних имён.
            saved_mut = dict(self._mut)
            self._mut[stmt.var] = False
            try:
                for s in stmt.body:
                    self._check_stmt(s, body_env)
                if stmt.invariant is not None:
                    # B31: инвариант for видит переменную цикла и внешние имена.
                    self._check_bool(
                        self._check_expr(stmt.invariant, body_env),
                        stmt.span, "invariant")
            finally:
                self._mut = saved_mut
        elif isinstance(stmt, While):
            self._check_bool(self._check_expr(stmt.cond, env),
                             stmt.span, "условие while")
            if stmt.invariant is not None:
                self._check_bool(self._check_expr(stmt.invariant, env),
                                 stmt.span, "invariant")
            else:
                # docs/02-syntax.md §9: while требует явный инвариант —
                # иначе цикл считается ненадёжным (P4).
                self._error(stmt.span,
                            "цикл while: требуется явный invariant")
            for s in stmt.body:
                self._check_stmt(s, env)
        elif isinstance(stmt, ExprStmt):
            self._check_expr(stmt.expr, env)
        # Неизвестные узлы парсер не порождает — пропускаем.

    # -- expressions ---------------------------------------------------------

    def _mark_name_used(self, name: str) -> None:
        """Пометить использование имени в окружении (для let/var)."""
        self._used.add(name)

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
        if isinstance(expr, Old):
            # Спецформа контрактов: только в ensures, не вложенная.
            if not self._in_ensures:
                self._error(expr.span, "old(...) допустим только в ensures")
            if self._in_old:
                self._error(expr.span, "old(...) не может быть вложенным")
            # Внутри old(...) нет `result`: до входа в функцию его ещё нет.
            old_env = {k: v for k, v in env.items() if k != "result"}
            self._in_old = True
            try:
                return self._check_expr(expr.inner, old_env)
            finally:
                self._in_old = False
        if isinstance(expr, Name):
            self._used.add(expr.name)
            if expr.name in env:
                return env[expr.name]
            # Встроенный None — значение Option без полезной нагрузки.
            if expr.name == "None":
                return TypeRef("Option", [None])
            # Юнит-вариант перечисления (без полей) — значение самого себя.
            if expr.name in self.variants:
                enum_name, variant = self.variants[expr.name]
                if variant.fields:
                    self._error(
                        expr.span,
                        f"вариант '{expr.name}' требует аргументов "
                        f"({len(variant.fields)})",
                    )
                    return None
                return TypeRef(enum_name)
            self._error(expr.span, f"неизвестное имя '{expr.name}'")
            return None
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
        if isinstance(expr, Await):
            # B52: await разрешён только внутри async-функций.
            if not getattr(self, '_in_async', False):
                self._error(expr.span,
                            "await используется вне async-функции: "
                            "пометьте функцию ключевым словом async")
            inner_t = self._check_expr(expr.inner, env)
            # B52: await разворачивает Task(t) → t (для вызова
            # синхронной функции, которая даёт Task(t)).
            return self._unwrap_task(inner_t)
        if isinstance(expr, Call):
            return self._check_call(expr, env)
        if isinstance(expr, FieldAccess):
            obj_t = self._check_expr(expr.obj, env)
            # Если объект — доменный тип, тип поля известен из объявления:
            # это даёт проверку выражений вида `account.balance` и ловит
            # обращение к несуществующему полю.
            decl = self.types.get(obj_t.name) if obj_t is not None else None
            if isinstance(decl, StructDecl):
                for f in decl.fields:
                    if f.name == expr.field:
                        return f.ty
                self._error(
                    expr.span,
                    f"у типа '{decl.name}' нет поля '{expr.field}'")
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
            subject_type = self._check_expr(expr.subject, env)
            self._check_match_exhaustive(expr, subject_type)
            for pattern, body in expr.arms:
                arm_env = dict(env)
                self._bind_pattern(pattern, arm_env, subject_type)
                self._check_expr(body, arm_env)
            return None
        if isinstance(expr, Lambda):
            return self._check_lambda(expr, env)
        if isinstance(expr, StructLit):
            return self._check_struct_lit(expr, env)
        return None

    def _check_lambda(self, expr, env: Dict[str, TypeRef]) -> Optional[TypeRef]:
        """Проверить лямбду: fn(params) -> RetTy { body }."""
        from anastasia.ast import Lambda, TypeRef, FnType
        # Создание окружения для параметров
        lambda_env = dict(env)
        param_tys = []
        for name, ty in expr.params:
            if ty is not None:
                lambda_env[name] = ty
                param_tys.append(ty)
            else:
                # Параметр без аннотации — тип неизвестен
                # (выведется из контекста использования)
                param_tys.append(None)
        # Проверка тела
        self._check_expr(expr.body, lambda_env)
        # Возвращаемый тип
        if expr.ret_ty is not None:
            ret_ty = expr.ret_ty
        else:
            # Если нет аннотации — тип выводится из тела
            ret_ty = getattr(expr.body, 'ty', None)
        # Возвращаем FnType — полный тип лямбды
        return FnType(params=param_tys, ret=ret_ty)

    def _check_struct_lit(self, expr, env: Dict[str, TypeRef]) -> Optional[TypeRef]:
        """Проверить литерал доменного типа `Name { field: expr, ... }`."""
        decl = self.types.get(expr.name)
        if not isinstance(decl, StructDecl):
            self._error(expr.span, f"неизвестный тип '{expr.name}'")
            return None
        for field_name, field_expr in expr.fields:
            declared = next(
                (f for f in decl.fields if f.name == field_name), None
            )
            if declared is None:
                self._error(
                    field_expr.span,
                    f"у типа '{expr.name}' нет поля '{field_name}'",
                )
                continue
            got = self._check_expr(field_expr, env)
            if not type_eq(got, declared.ty):
                self._error(
                    field_expr.span,
                    f"поле '{field_name}' типа '{expr.name}': "
                    f"{fmt_type(got)} не соответствует {fmt_type(declared.ty)}",
                )
        return TypeRef(expr.name)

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
                self._error_typed(expr.span, TypeError_.arity_mismatch(
                    *self._pos(expr.span), len(param_tys), len(expr.args),
                    context={"функция": callee.name},
                ))
            else:
                for arg, pty in zip(expr.args, param_tys):
                    at = self._check_expr(arg, env)
                    if not self._builtin_arg_ok(pty, at):
                        self._error_typed(arg.span, TypeError_.type_mismatch(
                            *self._pos(arg.span),
                            fmt_type(pty), fmt_type(at),
                            context={"функция": callee.name},
                        ))
            return ret_ty
        # Встроенные конструкторы Option/Result: типизируются по аргументу.
        if isinstance(callee, Name) and callee.name in ("Some", "Ok", "Err"):
            if len(expr.args) != 1:
                self._error(
                    expr.span,
                    f"конструктор '{callee.name}': ожидается 1 аргумент, "
                    f"получено {len(expr.args)}",
                )
                for a in expr.args:
                    self._check_expr(a, env)
                return None
            at = self._check_expr(expr.args[0], env)
            if callee.name == "Some":
                return TypeRef("Option", [at])
            if callee.name == "Ok":
                return TypeRef("Result", [at, None])
            return TypeRef("Result", [None, at])
        # Пользовательские перечисления: конструктор варианта.
        if isinstance(callee, Name) and callee.name in self.variants:
            enum_name, variant = self.variants[callee.name]
            if len(expr.args) != len(variant.fields):
                self._error(
                    expr.span,
                    f"вариант '{callee.name}': полей "
                    f"{len(variant.fields)}, получено аргументов "
                    f"{len(expr.args)}",
                )
                for a in expr.args:
                    self._check_expr(a, env)
                return None
            for arg, fty in zip(expr.args, variant.fields):
                at = self._check_expr(arg, env)
                if not type_eq(at, fty):
                    self._error(
                        arg.span,
                        f"аргумент варианта '{callee.name}': "
                        f"{fmt_type(at)} не соответствует {fmt_type(fty)}",
                    )
            return TypeRef(enum_name)
        # Пользовательские функции
        if isinstance(callee, Name):
            self._mark_name_used(callee.name)
            if callee.name not in self.functions:
                # Проверка: может быть лямбдой в переменной?
                var_ty = env.get(callee.name)
                from .ast import FnType
                if isinstance(var_ty, FnType):
                    # Вызов лямбды: проверяем аргументы
                    for i, arg in enumerate(expr.args):
                        at = self._check_expr(arg, env)
                        if i < len(var_ty.params):
                            param_ty = var_ty.params[i]
                            if param_ty is not None and not type_eq(at, param_ty):
                                self._error(arg.span,
                                            f"аргумент {i+1} лямбды: "
                                            f"{fmt_type(at)} не соответствует "
                                            f"{fmt_type(param_ty)}")
                    return var_ty.ret
                self._error_typed(callee.span, TypeError_(
                    self._pos(callee.span)[0], self._pos(callee.span)[1],
                    "unknown_function",
                    f"вызов неизвестной функции '{callee.name}'",
                    suggestion=f"объявите функцию '{callee.name}' "
                               f"или проверьте опечатку в имени",
                ))
                for a in expr.args:
                    self._check_expr(a, env)
                return
            fn = self.functions[callee.name]
            if len(expr.args) != len(fn.params):
                self._error_typed(expr.span, TypeError_.arity_mismatch(
                    *self._pos(expr.span), len(fn.params), len(expr.args),
                    context={"функция": fn.name},
                ))
                for a in expr.args:
                    self._check_expr(a, env)
                return
            # B55: Проверка generic-вызова (типизация контрактов).
            self._check_generic_call(fn, expr.args)
            # B52: async-функция из синхронного контекста запрещена.
            if fn.is_async and not getattr(self, '_in_async', False):
                self._error(expr.span,
                            f"async-функция '{fn.name}' не может вызываться "
                            f"из синхронного контекста. "
                            f"Добавьте await перед вызовом или оберните "
                            f"код в async-функцию.")
            # B51+B56+B57: Вывод типов для дженерик-функций.
            # Собираем маппинг generic_name -> конкретный тип из аргументов.
            generic_map: dict[str, TypeRef] = {}
            generic_names = {gp.name for gp in fn.type_params}
            for arg, param in zip(expr.args, fn.params):
                at = self._check_expr(arg, env)
                if not param.ty or at is None:
                    continue
                # Рекурсивное сопоставление паттерна параметра и фактического
                # типа аргумента: покрывает и листовой T, и Vec<T>, и вложенные
                # Vec<Vec<T>> (привязка T = Int из Vec[Vec[Int]]).
                self._match_generic(param.ty, at, generic_names, generic_map)
                if not type_eq(at, param.ty) and not self._has_generic_param(param.ty, generic_names):
                    self._error(arg.span,
                                f"аргумент '{param.name}' функции "
                                f"'{fn.name}': {fmt_type(at)} не "
                                f"соответствует {param.ty}")
            ret_ty = fn.return_ty
            if ret_ty and fn.type_params:
                ret_ty = self._resolve_type(ret_ty, generic_map)
            # B52: результат вызова async-функции — Task(t); t для await.
            if fn.is_async and fn.return_ty is not None:
                ret_ty = TypeRef("Task", [ret_ty])
            # Проверка эффектов
            callee_eff = self.effects.get(fn.name, frozenset({"pure"}))
            current_eff = self.current_effect or frozenset({"pure"})
            missing = callee_eff - frozenset({"pure"}) - current_eff
            if missing:
                names = ", ".join(sorted(missing))
                self._error(expr.span,
                            f"функция '{fn.name}' имеет эффект(ы) {names}, "
                            f"но окружающая функция их не объявляет")
            return ret_ty
        else:
            # Вызов не-имени: может быть лямбдой в callee
            callee_ty = self._check_expr(callee, env)
            from .ast import FnType
            if isinstance(callee_ty, FnType):
                for i, arg in enumerate(expr.args):
                    at = self._check_expr(arg, env)
                    if i < len(callee_ty.params):
                        param_ty = callee_ty.params[i]
                        if param_ty is not None and not type_eq(at, param_ty):
                            self._error(arg.span,
                                        f"аргумент {i+1} лямбды: "
                                        f"{fmt_type(at)} не соответствует "
                                        f"{fmt_type(param_ty)}")
                return callee_ty.ret
            for a in expr.args:
                self._check_expr(a, env)

    def _resolve_type(self, ty, generic_map: dict):
        """Заменить generic-имена на конкретные типы из generic_map."""
        if isinstance(ty, TypeRef):
            if ty.name in generic_map:
                return generic_map[ty.name]
            if ty.args:
                new_args = [self._resolve_type(a, generic_map) for a in ty.args]
                return TypeRef(ty.name, new_args)
        return ty

    def _match_generic(self, pattern: TypeRef, actual: TypeRef,
                       generic_names: set, result: dict) -> None:
        """Рекурсивно сопоставить тип-паттерн с фактическим типом.

        Заполняет `result` (generic_name -> TypeRef) для всех найденных
        параметров. Работает для вложенных контейнеров: `Vec<Vec<T>>`
        против `Vec[Vec[Int]]` даёт `T = Int`.
        """
        if pattern.name in generic_names and not pattern.args:
            # Листовой generic-параметр — привязываем весь фактический тип.
            if pattern.name not in result:
                result[pattern.name] = actual
            return
        if pattern.name != actual.name or not pattern.args:
            return
        # Контейнеры: сопоставляем аргументы по позициям.
        if len(pattern.args) != len(actual.args):
            return
        for p_arg, a_arg in zip(pattern.args, actual.args):
            self._match_generic(p_arg, a_arg, generic_names, result)

    def _has_generic_param(self, pattern: TypeRef, generic_names: set) -> bool:
        """Проверить, содержит ли тип-паттерн generic-параметры."""
        if pattern.name in generic_names:
            return True
        if pattern.args:
            return any(self._has_generic_param(a, generic_names) for a in pattern.args)
        return False

    def _unwrap_task(self, ty: Optional[TypeRef]) -> Optional[TypeRef]:
        """Тип выражения, дающего Task(t) → t (для async-вызова, B52)."""
        if ty is not None and ty.name == "Task" and ty.args:
            return ty.args[0]
        return ty

    def _call_async_result(self, fn: "Function") -> Optional[TypeRef]:
        """Тип результата async-вызова: Task(t) для async-функции."""
        if fn.is_async and fn.return_ty is not None:
            return TypeRef("Task", [fn.return_ty])
        return fn.return_ty

    @staticmethod
    def _builtin_arg_ok(pty, at: Optional[TypeRef]) -> bool:
        """Сравнить тип аргумента встроенной функции с объявленным.

        Поддерживает объединение типов (TypeUnion): аргумент принимает
        любое из перечисленных имён.
        """
        if isinstance(pty, TypeUnion):
            return at is not None and at.name in pty.names
        # Lambda и Any — плейсхолдеры для функций высших порядков
        if isinstance(pty, TypeRef) and pty.name in ("Lambda", "Any"):
            return True
        return type_eq(at, pty)

    def _bind_pattern(self, pattern, env: Dict[str, TypeRef],
                      subject_type: Optional[TypeRef] = None) -> None:
        """Связывает имена шаблона match-выражения в окружение.

        Имена связываются с типом, соответствующим шаблону: wildcard —
        с типом всего выражения, конструктор — с типом его аргумента.
        Если тип неизвестен, связывается None (совместим со всем).
        """
        if isinstance(pattern, PatternName):
            env.setdefault(pattern.name, subject_type)
        elif isinstance(pattern, PatternCall):
            sub_type = self._pattern_sub_type(pattern, subject_type)
            for sub in pattern.subs:
                if isinstance(sub, PatternName):
                    env.setdefault(sub.name, sub_type)
                else:
                    self._bind_pattern(sub, env, sub_type)

    def _pattern_sub_type(self, pattern, subject_type: Optional[TypeRef]):
        """Тип, связываемый подшаблоном конструктора (best-effort)."""
        if subject_type is None:
            return None
        name = subject_type.name
        if name == "Option" and pattern.name == "Some":
            return subject_type.args[0] if subject_type.args else None
        if name == "Result":
            if pattern.name == "Ok" and subject_type.args:
                return subject_type.args[0]
            if pattern.name == "Err" and len(subject_type.args) > 1:
                return subject_type.args[1]
        decl = self.types.get(name)
        if isinstance(decl, EnumDecl):
            for variant in decl.variants:
                if variant.name == pattern.name and len(variant.fields) == 1:
                    return variant.fields[0]
        return None

    def _check_match_exhaustive(self, expr, subject_type: Optional[TypeRef]) -> None:
        """Проверить, что match перечисляет все варианты subject-перечисления."""
        if subject_type is None:
            return
        name = subject_type.name
        if name == "Option":
            variants = {"Some", "None"}
        elif name == "Result":
            variants = {"Ok", "Err"}
        elif name in self.types and isinstance(self.types[name], EnumDecl):
            variants = {v.name for v in self.types[name].variants}
        else:
            return  # Неизвестный тип — не ограничиваем.
        covered: set = set()
        wildcard = False
        for pattern, _body in expr.arms:
            if isinstance(pattern, PatternName):
                if pattern.name == "_":
                    wildcard = True
                else:
                    covered.add(pattern.name)
            elif isinstance(pattern, PatternCall):
                covered.add(pattern.name)
        if wildcard:
            return
        missing = variants - covered
        if missing:
            names = ", ".join(sorted(missing))
            self._error(expr.span, f"match: не покрыты варианты: {names}")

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

    def _pos(self, span):
        """(line, col) из span; пустой span → (0, 0)."""
        return (span[0] if span else 0, span[1] if span else 0)

    def _error(self, span, message: str) -> None:
        line, col = self._pos(span)
        self.diagnostics.append(Diagnostic(line, col, message))

    def _error_typed(self, span, error: TypeError_) -> None:
        """Структурированная ошибка (B49): Diagnostic с однострочным
        сообщением и контекстом отдельным полем detail."""
        self.diagnostics.append(Diagnostic(
            error.line, error.col, error.message, detail=error.detail()))
        self.structured.append(error)

    def _error_typed_msg(self, span, message: str, error: TypeError_) -> None:
        """Структурированная ошибка с кастомным message."""
        self.diagnostics.append(Diagnostic(
            error.line, error.col, message, detail=error.detail()))
        self.structured.append(error)

    def _warn(self, span, message: str) -> None:
        line, col = span if span else (0, 0)
        self.diagnostics.append(Diagnostic(line, col, message, warning=True))

    def _numeric_result(self, lt, rt) -> TypeRef:
        if lt is not None and lt.name == "Decimal":
            return TypeRef("Decimal")
        if rt is not None and rt.name == "Decimal":
            return TypeRef("Decimal")
        return TypeRef("Int")


def check_module(module: Module,
                 require_sections: bool = True) -> List[Diagnostic]:
    """Удобная обёртка: проверить модуль и вернуть diagnostics.

    ``require_sections=False`` отключает проверку обязательности секций
    сигнатуры (docs/02 §5); используется только изолированными тестами
    других подсистем. Боевые входы (CLI ``check``) всегда строгие.
    """
    return Typer().check_module(module, require_sections=require_sections)
