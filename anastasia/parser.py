"""Парсер языка Anastasia: токенный поток -> AST.

Рекурсивный спуск. Новый-токены значимы: они отделяют строки предикатов
и statements. Пустые группы NEWLINE сворачиваются.

Поддерживаемое ядро:
  module, import, func с секциями effects/requires/ensures,
  enum/type (синоним struct) — типы с полями, вариантами и необязательным
  инвариантом `invariant <expr>`, let/var, присваивание (имени и полю
  записи), return,
  if/else, for-in, while+invariant, match (выражение и statement),
  арифметика/сравнения, вызовы, доступ к полям, литералы,
  спецформа контрактов old(<expr>).
"""
from __future__ import annotations

from typing import List, Optional

from .lexer import Token


class ParseError(Exception):
    def __init__(self, message: str, line: int, col: int):
        super().__init__(message)
        self.line = line
        self.col = col


class Parser:
    def __init__(self, tokens: List[Token], source: str):
        self.tokens = tokens
        self.source = source
        self.pos = 0
        # Пока True, `Name { ... }` не трактуется как литерал записи.
        # Нужно при разборе клаузы `invariant <expr>` структуры: тело
        # структуры (`{ field: Type ... }`) синтаксически похоже на литерал,
        # и выражение-имя (`invariant flag`) иначе «съест» его.
        self._no_struct_lit = False

    # ------------------------------------------------------------------ utils
    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else self.tokens[-1]

    def at(self, kind: str, text: Optional[str] = None) -> bool:
        t = self.peek()
        return t.kind == kind and (text is None or t.text == text)

    def at_kw(self, *texts: str) -> bool:
        t = self.peek()
        return t.kind == "KW" and t.text in texts

    def next(self) -> Token:
        t = self.peek()
        if t.kind != "EOF":
            self.pos += 1
        return t

    def expect_kw(self, text: str) -> Token:
        if not self.at("KW", text):
            t = self.peek()
            raise ParseError(f"ожидался ключ '{text}', получено {t.text!r}", t.line, t.col)
        return self.next()

    def expect_punct(self, text: str) -> Token:
        if not self.at("PUNCT", text):
            t = self.peek()
            raise ParseError(f"ожидался '{text}', получено {t.text!r}", t.line, t.col)
        return self.next()

    def skip_newlines(self) -> None:
        while self.at("NEWLINE"):
            self.next()

    def err(self, message: str) -> ParseError:
        t = self.peek()
        return ParseError(message, t.line, t.col)

    # ----------------------------------------------------------------- module
    def parse_module(self):
        from .ast import Module, Import
        decls = []
        name = "main"
        self.skip_newlines()
        if self.at_kw("module"):
            self.next()
            name_tok = self.next()
            if name_tok.kind != "NAME":
                raise ParseError("ожидалось имя модуля", name_tok.line, name_tok.col)
            name = name_tok.text
            self.skip_newlines()
        while not self.at("EOF"):
            start = self.peek()
            if self.at_kw("import"):
                self.next()
                mod_tok = self.next()
                if mod_tok.kind != "NAME":
                    raise ParseError(
                        f"ожидалось имя модуля, получено {mod_tok.text!r}",
                        mod_tok.line, mod_tok.col)
                # B58: alias + selective import:
                #   import m                       -> alias=None, names=None
                #   import m as a                  -> alias='a', names=None
                #   import m as a { double, add }  -> alias='a', names=[...]
                #   import m { double }            -> alias=None, names=[...]
                alias = None
                if self.at_kw("as"):
                    self.next()
                    alias_tok = self.next()
                    if alias_tok.kind not in ("NAME", "KW"):
                        raise ParseError(
                            f"ожидался псевдоним после 'as', получено {alias_tok.text!r}",
                            alias_tok.line, alias_tok.col)
                    alias = alias_tok.text
                names = None
                if self.at("PUNCT", "{"):
                    self.next()
                    names = []
                    while not self.at("PUNCT", "}"):
                        if names:
                            self.expect_punct(",")
                        name_tok = self.next()
                        if name_tok.kind != "NAME":
                            raise ParseError(
                                f"ожидалось имя, получено {name_tok.text!r}",
                                name_tok.line, name_tok.col)
                        names.append(name_tok.text)
                    self.expect_punct("}")
                decls.append(Import(mod_tok.text, alias, names,
                                    (mod_tok.line, mod_tok.col)))
            elif self.at_kw("func"):
                decls.append(self._mark(self.parse_func(), start))
            elif self.at_kw("async"):
                async_tok = self.next()
                if not self.at_kw("func"):
                    raise self.err(
                        f"после 'async' ожидалось 'func', "
                        f"получено {self.peek().text!r}")
                # Не consumption-им func — parse_func сделает это сам
                decls.append(self._mark(self.parse_func(async_mode=True), async_tok))
            elif self.at_kw("enum"):
                decls.append(self._mark(self._parse_enum(), start))
            elif self.at_kw("struct", "type"):
                decls.append(self._mark(self._parse_struct(), start))
            elif self.at_kw("trait"):
                decls.append(self._mark(self._parse_trait(), start))
            elif self.at_kw("impl"):
                decls.append(self._mark(self._parse_impl(), start))
            elif self.at_kw("let", "var"):
                decls.append(self._mark(self.parse_let_stmt(), start))
            else:
                raise self.err(f"неожиданный токен {self.peek().text!r} на уровне модуля")
            self.skip_newlines()
        return Module(name=name, decls=decls)

    @staticmethod
    def _mark(node, tok):
        """Проставить узлу позицию первого токена (если ещё не проставлена)."""
        if getattr(node, "span", ()) == ():
            node.span = (tok.line, tok.col)
        return node

    # ------------------------------------------------------------------- func
    def parse_type_params(self):
        """B48: разбор списка дженериков функции ``<T, U>``."""
        from .ast import GenericParam, TypeRef
        params: List[GenericParam] = []
        if not self.at("PUNCT", "<"):
            return params
        self.next()
        while True:
            t = self.next()
            if t.kind not in ("NAME", "KW"):
                raise ParseError("ожидалось имя параметра типа",
                                 t.line, t.col)
            bounds: List[TypeRef] = []
            if self.at("PUNCT", ":"):
                self.next()
                bounds.append(self.parse_type())
                while self.at("PUNCT", ","):
                    self.next()
                    bounds.append(self.parse_type())
            params.append(GenericParam(t.text, bounds))
            if self.at("PUNCT", ","):
                self.next()
                continue
            break
        self.expect_punct(">")
        return params

    def parse_func(self, async_mode: bool = False):
        from .ast import Function, Param
        func_tok = self.peek()
        self.expect_kw("func")
        name_tok = self.next()
        if name_tok.kind not in ("NAME", "KW"):
            raise ParseError("ожидалось имя функции", name_tok.line, name_tok.col)
        # B48: дженерики функции ``func<T>(x: T) -> T``
        type_params = self.parse_type_params()
        self.expect_punct("(")
        params: List[Param] = []
        if not self.at("PUNCT", ")"):
            while True:
                pname = self.next()
                self.expect_punct(":")
                pty = self.parse_type()
                params.append(Param(pname.text, pty))
                if self.at("PUNCT", ","):
                    self.next()
                    continue
                break
        self.expect_punct(")")
        return_ty = None
        if self.at("PUNCT", "->"):
            self.next()
            return_ty = self.parse_type()
        # секции: любой порядок, все необязательны; разделены новыми строками
        effects = None
        requires = []
        ensures = []
        measure = None
        cost = None
        self.skip_newlines()
        while self.at_kw("effects", "requires", "ensures", "measure", "cost"):
            kw = self.peek().text
            self.next()
            self.expect_punct(":")
            if kw == "effects":
                # список эффектов через запятую: `effects: IO, State`
                parts = [self.next().text]
                while self.at("PUNCT", ","):
                    self.next()
                    parts.append(self.next().text)
                effects = ", ".join(parts)
            elif kw == "measure":
                # B24: кортеж компонент через запятую; порядок компонент —
                # лексикографический (m1 приоритетнее m2 и т.д.).
                measure = [self.parse_expr()]
                while self.at("PUNCT", ","):
                    self.next()
                    measure.append(self.parse_expr())
            elif kw == "cost":
                # B46: аннотация сложности: `cost: time = O(n log n), space = O(n)`
                cost = self.parse_cost_annotation()
            else:
                preds = self.parse_predicate_block()
                if kw == "requires":
                    requires.extend(preds)
                else:
                    ensures.extend(preds)
            self.skip_newlines()
        body = self.parse_block()
        fn = Function(
            name=name_tok.text,
            params=params,
            return_ty=return_ty,
            effects=effects,
            requires=requires,
            ensures=ensures,
            measure=measure,
            cost=cost,
            is_async=async_mode,
            type_params=type_params,
            body=body,
        )
        fn.span = (func_tok.line, func_tok.col)
        return fn

    def parse_predicate_block(self):
        """Список предикатов: выражения, разделённые новыми строками."""
        preds = []
        preds.append(self.parse_expr())
        while True:
            # собираем переводы строк
            saw_newline = False
            while self.at("NEWLINE"):
                self.next()
                saw_newline = True
            if not saw_newline:
                break
            # если следующее — начало секции/блока/конец, выходим
            t = self.peek()
            if t.kind == "EOF" or t.kind == "KW" and t.text in (
                "effects", "requires", "ensures", "measure", "cost"
            ) or (t.kind == "PUNCT" and t.text == "{"):
                break
            preds.append(self.parse_expr())
        return preds

    def parse_cost_annotation(self):
        """B46: ``time = O(n log n), space = O(n)``."""
        from .ast import CostAnnotation
        time_str = None
        space_str = None
        # Читаем до конца секции (до новой строки или `{`)
        while True:
            t = self.peek()
            if t.kind == "EOF" or t.kind == "KW" and t.text in (
                "effects", "requires", "ensures", "measure", "cost"
            ) or (t.kind == "PUNCT" and t.text == "{"):
                break
            if t.kind == "NAME" and t.text in ("time", "space"):
                key = t.text
                self.next()
                self.expect_punct("=")
                # Считываем значение до запятой или конца секции
                # Собираем токены, включая скобки
                parts = []
                while True:
                    t = self.peek()
                    if t.kind == "EOF":
                        break
                    if t.kind == "PUNCT" and t.text in (",", "{"):
                        break
                    if t.kind == "NAME" and t.text in ("time", "space"):
                        break
                    tok = self.next()
                    parts.append(tok.text)
                # Убираем пробелы вокруг скобок для красоты
                val = "".join(parts)
                val = val.replace(" ( ", " (").replace(" ) ", ") ")
                val = val.replace("( ", "(").replace(" )", ")")
                if key == "time":
                    time_str = val
                else:
                    space_str = val
            elif self.at("PUNCT", ","):
                self.next()
            else:
                # Неизвестный токен — пропускаем
                self.next()
        return CostAnnotation(time=time_str, space=space_str)


    # ------------------------------------------------------------- enum/struct
    def _parse_enum(self):
        """`enum Name { Variant(Types...) ... }` — варианты через новые строки."""
        from .ast import EnumDecl, Variant
        name_tok = self.peek()
        self.expect_kw("enum")
        name = self.next()
        if name.kind != "NAME":
            raise ParseError("ожидалось имя перечисления", name.line, name.col)
        self.expect_punct("{")
        variants: List[Variant] = []
        self.skip_newlines()
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла в enum")
            vname = self.next()
            if vname.kind != "NAME":
                raise ParseError("ожидалось имя варианта", vname.line, vname.col)
            fields: List[TypeRef] = []
            if self.at("PUNCT", "("):
                self.next()
                if not self.at("PUNCT", ")"):
                    fields.append(self.parse_type())
                    while self.at("PUNCT", ","):
                        self.next()
                        fields.append(self.parse_type())
                self.expect_punct(")")
            variants.append(Variant(vname.text, fields))
            self.skip_newlines()
        self.expect_punct("}")
        return EnumDecl(name=name.text, variants=variants, span=(name_tok.line, name_tok.col))

    def _parse_struct(self):
        """`type Name [invariant <expr>] { field: Type ... }` (синоним —
        `struct Name ...`) — поля через новые строки. Необязательный
        инвариант задаёт обязательство, верное для любого корректного
        значения типа (docs/02-syntax.md §8)."""
        from .ast import StructDecl, StructField
        name_tok = self.peek()
        if not self.at_kw("struct", "type"):
            t = self.peek()
            raise ParseError(
                f"ожидался ключ 'type' или 'struct', получено {t.text!r}",
                t.line, t.col)
        self.next()
        name = self.next()
        if name.kind != "NAME":
            raise ParseError("ожидалось имя записи", name.line, name.col)
        invariant = None
        if self.at_kw("invariant"):
            self.next()
            # Инвариант — выражение; тело структуры за ним не должно быть
            # принято за литерал записи (см. комментарий в __init__).
            self._no_struct_lit = True
            try:
                invariant = self.parse_expr()
            finally:
                self._no_struct_lit = False
        self.expect_punct("{")
        fields: List[StructField] = []
        self.skip_newlines()
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла в struct")
            fname = self.next()
            if fname.kind != "NAME":
                raise ParseError("ожидалось имя поля", fname.line, fname.col)
            self.expect_punct(":")
            fty = self.parse_type()
            fields.append(StructField(fname.text, fty))
            self.skip_newlines()
            if self.at("PUNCT", ","):
                self.next()
                self.skip_newlines()
        self.expect_punct("}")
        return StructDecl(name=name.text, fields=fields, invariant=invariant,
                          span=(name_tok.line, name_tok.col))

    # ------------------------------------------------------------------ trait
    def _parse_trait(self):
        """`trait Name [invariant <expr>] { predicate name(...) ... }`."""
        from .ast import TraitDecl
        name_tok = self.peek()
        self.expect_kw("trait")
        name = self.next()
        if name.kind != "NAME":
            raise ParseError("ожидалось имя трейта", name.line, name.col)
        invariant = None
        if self.at_kw("invariant"):
            self.next()
            invariant = self.parse_expr()
        self.skip_newlines()
        self.expect_punct("{")
        predicates: List[tuple] = []
        self.skip_newlines()
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла в trait")
            if self.at_kw("predicate"):
                self.next()
                pname = self.next()
                if pname.kind != "NAME":
                    raise ParseError("ожидалось имя предиката",
                                     pname.line, pname.col)
                self.expect_punct("(")
                params: List[str] = []
                if not self.at("PUNCT", ")"):
                    while True:
                        p = self.next()
                        if p.kind != "NAME":
                            raise ParseError("ожидалось имя параметра",
                                             p.line, p.col)
                        params.append(p.text)
                        if self.at("PUNCT", ","):
                            self.next()
                            continue
                        break
                    self.expect_punct(")")
                self.expect_punct("{")
                body = self.parse_expr()
                self.expect_punct("}")
                predicates.append((pname.text, params, body))
            else:
                raise self.err(
                    f"ожидался 'predicate', получено {self.peek().text!r}")
            self.skip_newlines()
        self.expect_punct("}")
        return TraitDecl(name=name.text, predicates=predicates,
                         invariant=invariant,
                         span=(name_tok.line, name_tok.col))

    # ------------------------------------------------------------------ impl
    def _parse_impl(self):
        """`impl Trait for Type { predicate name(...) { ... } }`."""
        from .ast import TraitImpl
        name_tok = self.peek()
        self.expect_kw("impl")
        trait_name = self.next()
        if trait_name.kind not in ("NAME", "KW"):
            raise ParseError("ожидалось имя трейта", trait_name.line,
                             trait_name.col)
        self.expect_kw("for")
        type_name = self.next()
        if type_name.kind not in ("NAME", "KW"):
            raise ParseError("ожидалось имя типа", type_name.line,
                             type_name.col)
        self.expect_punct("{")
        impls: List[tuple] = []
        self.skip_newlines()
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла в impl")
            if self.at_kw("predicate"):
                self.next()
                pname = self.next()
                if pname.kind != "NAME":
                    raise ParseError("ожидалось имя предиката",
                                     pname.line, pname.col)
                self.expect_punct("(")
                params: List[str] = []
                if not self.at("PUNCT", ")"):
                    while True:
                        p = self.next()
                        if p.kind != "NAME":
                            raise ParseError("ожидалось имя параметра",
                                             p.line, p.col)
                        params.append(p.text)
                        if self.at("PUNCT", ","):
                            self.next()
                            continue
                        break
                    self.expect_punct(")")
                self.expect_punct("{")
                body = self.parse_expr()
                self.expect_punct("}")
                impls.append((pname.text, params, body))
            else:
                raise self.err(
                    f"ожидался 'predicate', получено {self.peek().text!r}")
            self.skip_newlines()
        self.expect_punct("}")
        return TraitImpl(trait_name=trait_name.text,
                         type_name=type_name.text, impls=impls,
                         span=(name_tok.line, name_tok.col))

    # ------------------------------------------------------------------- type
    def parse_type(self):
        from .ast import TypeRef
        tok = self.next()
        if tok.kind not in ("NAME", "KW"):
            raise ParseError("ожидалось имя типа", tok.line, tok.col)
        name = tok.text
        # Квалифицированные имена типов: `money.Money`, `geom.Point`.
        # Точка в имени типа — синтаксическая часть имени, а не оператор;
        # парсер не различает их без явного разбора цепочки.
        while self.at("PUNCT", "."):
            self.next()
            part = self.next()
            if part.kind != "NAME":
                raise ParseError(
                    "ожидалось имя после '.' в имени типа", part.line, part.col)
            name = name + "." + part.text
        args = []
        if self.at("PUNCT", "<"):
            self.next()
            args.append(self.parse_type())
            while self.at("PUNCT", ","):
                self.next()
                args.append(self.parse_type())
            self.expect_punct(">")
        return TypeRef(name, args)

    # ------------------------------------------------------------------ block
    def parse_block(self):
        self.skip_newlines()
        self.expect_punct("{")
        stmts = []
        self.skip_newlines()
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла: не закрыта '{'")
            stmts.append(self.parse_stmt())
            # Пропускаем терминаторы: `;` и переводы строк
            while self.at("PUNCT", ";") or self.at("NEWLINE"):
                self.next()
        self.expect_punct("}")
        return stmts

    # ----------------------------------------------------------------- stmts
    def parse_stmt(self):
        from .ast import (
            Let, Assign, Return, If, For, While, ExprStmt, FieldAssign,
            Name, FieldAccess,
        )
        start = self.peek()
        if self.at_kw("let", "var"):
            return self._mark(self.parse_let_stmt(), start)
        if self.at_kw("return"):
            self.next()
            if self.at("PUNCT", ";") or self.at("NEWLINE") or self.at("PUNCT", "}"):
                return self._mark(Return(None), start)
            value = self.parse_expr()
            return self._mark(Return(value), start)
        if self.at_kw("if"):
            return self._mark(self.parse_if(), start)
        if self.at_kw("for"):
            return self._mark(self.parse_for(), start)
        if self.at_kw("while"):
            return self._mark(self.parse_while(), start)
        if self.at_kw("match"):
            expr = self.parse_match_expr()
            return self._mark(ExprStmt(expr), start)
        # выражение-statement или присваивание
        first = self.parse_expr()
        if self.at("PUNCT", "="):
            if isinstance(first, Name):
                self.next()
                value = self.parse_expr()
                return self._mark(Assign(first.name, value), start)
            if isinstance(first, FieldAccess):
                self.next()
                value = self.parse_expr()
                return self._mark(FieldAssign(first, value), start)
        return self._mark(ExprStmt(first), start)

    def parse_let_stmt(self):
        from .ast import Let
        kw = self.next()  # let / var
        name = self.next()
        if name.kind != "NAME":
            raise ParseError("ожидалось имя привязки", name.line, name.col)
        # Пробуем разобрать тип: если сразу `=`, значит тип опущен (для lambda)
        ty = None
        if self.at("PUNCT", ":"):
            self.next()
            ty = self.parse_type()
        self.expect_punct("=")
        value = self.parse_expr()
        # Если значение — lambda, тип выводится автоматически
        if hasattr(value, 'params'):
            from .ast import TypeRef, FnType
            param_tys = [p[1] if p[1] is not None else TypeRef("Any") for p in value.params]
            ret_ty = value.ret_ty if value.ret_ty is not None else TypeRef("Any")
            ty = FnType(params=param_tys, ret=ret_ty)
        return Let(name.text, ty, value, mutable=(kw.text == "var"))

    def parse_if(self):
        from .ast import If
        self.expect_kw("if")
        cond = self.parse_expr()
        then = self.parse_block()
        else_branch = []
        self.skip_newlines()
        if self.at_kw("else"):
            self.next()
            if self.at_kw("if"):
                # else-if: сворачиваем во вложенный If
                inner = self.parse_if()
                else_branch = [inner]
            else:
                else_branch = self.parse_block()
        return If(cond, then, else_branch)

    def parse_for(self):
        from .ast import For
        self.expect_kw("for")
        var = self.next()
        if var.kind != "NAME":
            raise ParseError("ожидалось имя итератора", var.line, var.col)
        var_ty = None
        if self.at("PUNCT", ":"):
            self.next()
            var_ty = self.parse_type()
        self.expect_kw("in")
        iterable = self.parse_expr()
        invariant = None
        if self.at_kw("invariant"):
            self.next()
            invariant = self.parse_expr()
        body = self.parse_block()
        return For(var.text, var_ty, iterable, body, invariant=invariant)

    def parse_while(self):
        from .ast import While
        self.expect_kw("while")
        cond = self.parse_expr()
        invariant = None
        if self.at_kw("invariant"):
            self.next()
            invariant = self.parse_expr()
        body = self.parse_block()
        return While(cond, invariant, body)

    # ---------------------------------------------------------------- exprs
    def parse_expr(self):
        return self.parse_logic()

    def parse_logic(self):
        from .ast import BinOp
        left = self.parse_range()
        while self.at_kw("and") or self.at_kw("or"):
            op_tok = self.next()
            right = self.parse_range()
            left = BinOp(op_tok.text, left, right).with_span(op_tok)
        return left

    def parse_range(self):
        """Диапазон: start..end (включительный). Приоритет ниже сравнения:
        диапазоны не соизмеримы со сравнениями, поэтому не цепляются к ним."""
        from .ast import Range
        left = self.parse_cmp()
        if self.at("PUNCT", ".."):
            op_tok = self.next()
            right = self.parse_cmp()
            left = Range(left, right).with_span(op_tok)
        return left

    def parse_cmp(self):
        from .ast import BinOp
        left = self.parse_add()
        while True:
            if self.at("PUNCT", "=="):
                op_tok = self.next()
            elif self.at("PUNCT", "!="):
                op_tok = self.next()
            elif self.at("PUNCT", "<"):
                op_tok = self.next()
            elif self.at("PUNCT", "<="):
                op_tok = self.next()
            elif self.at("PUNCT", ">"):
                op_tok = self.next()
            elif self.at("PUNCT", ">="):
                op_tok = self.next()
            else:
                break
            right = self.parse_add()
            left = BinOp(op_tok.text, left, right).with_span(op_tok)
        return left

    def parse_add(self):
        from .ast import BinOp
        left = self.parse_mul()
        while self.at("PUNCT", "+") or self.at("PUNCT", "-"):
            op_tok = self.next()
            right = self.parse_mul()
            left = BinOp(op_tok.text, left, right).with_span(op_tok)
        return left

    def parse_mul(self):
        from .ast import BinOp
        left = self.parse_unary()
        while self.at("PUNCT", "*") or self.at("PUNCT", "/") or self.at("PUNCT", "%"):
            op_tok = self.next()
            right = self.parse_unary()
            left = BinOp(op_tok.text, left, right).with_span(op_tok)
        return left

    def parse_unary(self):
        from .ast import UnaryOp, Await
        if self.at_kw("await"):
            op_tok = self.next()
            inner = self.parse_unary()
            return Await(inner).with_span(op_tok)
        if self.at("PUNCT", "-") or self.at("PUNCT", "!"):
            op_tok = self.next()
            return UnaryOp(op_tok.text, self.parse_unary()).with_span(op_tok)
        if self.at_kw("not"):
            op_tok = self.next()
            return UnaryOp("!", self.parse_unary()).with_span(op_tok)
        return self.parse_primary()

    def parse_primary(self):
        from .ast import (
            Literal, Name, Call, FieldAccess, MatchExpr, Paren, Index, VecLit,
            StructLit, Old, Lambda,
        )
        tok = self.peek()
        # Явная лямбда: fn(params) -> RetTy { body }
        if tok.kind == "KW" and tok.text == "fn":
            return self._parse_lambda_fn(tok)
        # Спецформа контрактов old(<expr>): значение выражения до входа
        # в функцию (docs/02-syntax.md §7). Контекстное слово, не ключевое:
        # `old` остаётся допустимым именем поля/переменной.
        if (tok.kind == "NAME" and tok.text == "old"
                and self.peek(1).kind == "PUNCT"
                and self.peek(1).text == "("):
            self.next()
            self.next()
            inner = self.parse_expr()
            self.expect_punct(")")
            return self._parse_postfix(Old(inner).with_span(tok))
        # литералы
        if tok.kind == "NUM":
            self.next()
            value: object = float(tok.text) if "." in tok.text else int(tok.text)
            return Literal(value).with_span(tok)
        if tok.kind == "STR":
            self.next()
            return Literal(tok.text).with_span(tok)
        if tok.kind == "KW" and tok.text in ("true", "false"):
            self.next()
            return Literal(tok.text == "true").with_span(tok)
        # скобочная группа
        if self.at("PUNCT", "("):
            self.next()
            e = self.parse_expr()
            self.expect_punct(")")
            return self._parse_postfix(Paren(e).with_span(tok))
        # векторный литерал [a, b, c] (пустой [] допустим)
        if self.at("PUNCT", "["):
            self.next()
            items = []
            if not self.at("PUNCT", "]"):
                items.append(self.parse_expr())
                while self.at("PUNCT", ","):
                    self.next()
                    items.append(self.parse_expr())
            self.expect_punct("]")
            return self._parse_postfix(VecLit(items).with_span(tok))
        # match как выражение
        if tok.kind == "KW" and tok.text == "match":
            return self.parse_match_expr().with_span(tok)
        # базовое имя затем постфиксная цепочка (.field или (args))
        if tok.kind == "NAME" or tok.kind == "KW":
            self.next()
            base: Expr = Name(tok.text).with_span(tok)
            # литерал записи `Name { field: value, ... }` — с бэктрекингом:
            # если `{` не начало записи (например, тело `match x {` или
            # `if x {`), возвращаем позицию обратно и остаёмся Name.
            lit = self._try_struct_lit(tok)
            if lit is not None:
                base = lit
            return self._parse_postfix(base)
        raise self.err(f"ожидалось выражение, получено {tok.text!r}")

    def _parse_postfix(self, base: Expr) -> Expr:
        """Постфиксная цепочка: .field, (args), [index]."""
        from .ast import FieldAccess, Call, Index
        while True:
            if self.at("PUNCT", "."):
                self.next()
                field_tok = self.next()
                if field_tok.kind != "NAME":
                    raise ParseError("ожидалось имя поля", field_tok.line, field_tok.col)
                base = FieldAccess(base, field_tok.text).with_span(field_tok)
            elif self.at("PUNCT", "("):
                self.next()
                args = []
                if not self.at("PUNCT", ")"):
                    args.append(self.parse_expr())
                    while self.at("PUNCT", ","):
                        self.next()
                        args.append(self.parse_expr())
                self.expect_punct(")")
                base = Call(base, args)
            elif self.at("PUNCT", "["):
                self.next()
                idx = self.parse_expr()
                self.expect_punct("]")
                base = Index(base, idx)
            else:
                break
        return base

    def _try_struct_lit(self, name_tok):
        """Пробует распарсить `Name { field: value, ... }` после имени.

        Возвращает узел StructLit либо None, если `{` не выглядит началом
        записи (с бэктрекингом позиция восстанавливается). Запись считается
        записью, если сразу за `{` (после перевода строк) идёт пара
        `имя :` — так `match x {`, `if x {` и тела блоков не путаются.
        """
        from .ast import StructLit
        if self._no_struct_lit:
            return None
        save = self.pos
        if not self.at("PUNCT", "{"):
            return None
        self.next()
        while self.at("NEWLINE"):
            self.next()
        first = self.peek()
        second = self.peek(1)
        if not (first.kind == "NAME"
                and second.kind == "PUNCT" and second.text == ":"):
            self.pos = save
            return None
        fields = []
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла в литерале записи")
            fname = self.next()
            if fname.kind != "NAME":
                raise ParseError("ожидалось имя поля", fname.line, fname.col)
            self.expect_punct(":")
            value = self.parse_expr()
            fields.append((fname.text, value))
            self.skip_newlines()
            if self.at("PUNCT", ","):
                self.next()
                self.skip_newlines()
        self.expect_punct("}")
        lit = StructLit(name=name_tok.text, fields=fields)
        lit.span = (name_tok.line, name_tok.col)
        return lit

    def parse_match_expr(self):
        from .ast import MatchExpr
        self.expect_kw("match")
        subject = self.parse_expr()
        self.expect_punct("{")
        arms = []
        self.skip_newlines()
        while not self.at("PUNCT", "}"):
            if self.at("EOF"):
                raise self.err("неожиданный конец файла в match")
            pattern = self.parse_pattern()
            self.expect_punct("=>")
            body = self.parse_expr()
            arms.append((pattern, body))
            self.skip_newlines()
            if self.at("PUNCT", ","):
                self.next()
                self.skip_newlines()
        self.expect_punct("}")
        return MatchExpr(subject, arms)

    def parse_pattern(self):
        from .ast import Pattern, PatternName, PatternCall
        tok = self.peek()
        if tok.kind in ("KW", "NAME"):
            self.next()
            if self.at("PUNCT", "("):
                self.next()
                subs = []
                if not self.at("PUNCT", ")"):
                    subs.append(self.parse_pattern())
                    while self.at("PUNCT", ","):
                        self.next()
                        subs.append(self.parse_pattern())
                self.expect_punct(")")
                return PatternCall(tok.text, subs=subs)
            return PatternName(tok.text)
        if tok.kind == "NUM":
            self.next()
            return Pattern(tok.text, literal=(float(tok.text) if "." in tok.text else int(tok.text)))
        raise self.err(f"ожидался шаблон, получено {tok.text!r}")

    def _parse_lambda_fn(self, tok):
        """Разбор явной лямбды: fn(x: Int) -> Int { x + 1 }."""
        from .ast import Lambda
        self.next()  # consume 'fn'
        self.expect_punct("(")
        params = []
        if not self.at("PUNCT", ")"):
            name_tok = self.next()
            if name_tok.kind not in ("NAME", "KW"):
                raise ParseError("ожидалось имя параметра", name_tok.line, name_tok.col)
            ty = None
            if self.at("PUNCT", ":"):
                self.next()
                ty = self.parse_type()
            params.append((name_tok.text, ty))
            while self.at("PUNCT", ","):
                self.next()
                name_tok = self.next()
                if name_tok.kind not in ("NAME", "KW"):
                    raise ParseError("ожидалось имя параметра", name_tok.line, name_tok.col)
                ty = None
                if self.at("PUNCT", ":"):
                    self.next()
                    ty = self.parse_type()
                params.append((name_tok.text, ty))
        self.expect_punct(")")
        # Возвращаемый тип (опциональный): -> Int
        ret_ty = None
        if self.at("PUNCT", "->"):
            self.next()
            ret_ty = self.parse_type()
        self.expect_punct("{")
        self.skip_newlines()
        body = self.parse_expr()
        self.skip_newlines()
        self.expect_punct("}")
        return Lambda(params=params, ret_ty=ret_ty, body=body).with_span(tok)


def parse(tokens: List[Token], source: str):
    parser = Parser(tokens, source)
    module = parser.parse_module()
    if not parser.at("EOF"):
        raise parser.err(f"лишние токены: {parser.peek().text!r}")
    return module