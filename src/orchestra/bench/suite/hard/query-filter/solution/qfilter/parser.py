"""Recursive-descent parser with proper AND/OR/NOT precedence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from qfilter.errors import FilterSyntaxError
from qfilter.lexer import tokenize
from qfilter.tokens import Token, TokenKind


@dataclass(frozen=True)
class Field:
    path: tuple[str, ...]


@dataclass(frozen=True)
class Literal:
    value: Any


@dataclass(frozen=True)
class Compare:
    left: Field
    op: str
    right: Literal


@dataclass(frozen=True)
class IsNull:
    field: Field
    negated: bool


@dataclass(frozen=True)
class InList:
    field: Field
    values: tuple[Any, ...]


@dataclass(frozen=True)
class NotExpr:
    inner: Expr


@dataclass(frozen=True)
class BinExpr:
    op: str  # "AND" or "OR"
    left: Expr
    right: Expr


Expr = Compare | IsNull | InList | NotExpr | BinExpr


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self._tokens = tokens
        self._pos = 0

    def _cur(self) -> Token:
        return self._tokens[self._pos]

    def _eat(self, kind: TokenKind) -> Token:
        tok = self._cur()
        if tok.kind is not kind:
            raise FilterSyntaxError(f"expected {kind.value}, got {tok.kind.value} at {tok.pos}")
        self._pos += 1
        return tok

    def parse(self) -> Expr:
        expr = self._parse_or()
        if self._cur().kind is not TokenKind.EOF:
            raise FilterSyntaxError(f"unexpected trailing token {self._cur().value!r}")
        return expr

    def _parse_or(self) -> Expr:
        node = self._parse_and()
        while self._cur().kind is TokenKind.OR:
            self._pos += 1
            node = BinExpr("OR", node, self._parse_and())
        return node

    def _parse_and(self) -> Expr:
        node = self._parse_unary()
        while self._cur().kind is TokenKind.AND:
            self._pos += 1
            node = BinExpr("AND", node, self._parse_unary())
        return node

    def _parse_unary(self) -> Expr:
        if self._cur().kind is TokenKind.NOT:
            self._pos += 1
            return NotExpr(self._parse_unary())
        if self._cur().kind is TokenKind.LPAREN:
            self._pos += 1
            inner = self._parse_or()
            self._eat(TokenKind.RPAREN)
            return inner
        return self._parse_predicate()

    def _parse_literal(self) -> Any:
        tok = self._cur()
        if tok.kind in (TokenKind.STRING, TokenKind.NUMBER, TokenKind.BOOL, TokenKind.NULL):
            self._pos += 1
            return tok.value
        raise FilterSyntaxError(f"expected literal, got {tok.kind.value} at {tok.pos}")

    def _parse_predicate(self) -> Expr:
        ident = self._eat(TokenKind.IDENT)
        field = Field(tuple(ident.value.split(".")))
        tok = self._cur()
        if tok.kind is TokenKind.IS:
            self._pos += 1
            neg = False
            if self._cur().kind is TokenKind.NOT:
                neg = True
                self._pos += 1
            self._eat(TokenKind.NULL)
            return IsNull(field, neg)
        if tok.kind is TokenKind.IN:
            self._pos += 1
            self._eat(TokenKind.LPAREN)
            vals: list[Any] = []
            if self._cur().kind is not TokenKind.RPAREN:
                vals.append(self._parse_literal())
                while self._cur().kind is TokenKind.COMMA:
                    self._pos += 1
                    vals.append(self._parse_literal())
            self._eat(TokenKind.RPAREN)
            return InList(field, tuple(vals))
        if tok.kind is TokenKind.OP:
            op = tok.value
            self._pos += 1
            val = self._parse_literal()
            if op == "~" and isinstance(val, str):
                try:
                    re.compile(val)
                except re.error as exc:
                    raise FilterSyntaxError(f"invalid regex {val!r}: {exc}") from exc
            return Compare(field, op, Literal(val))
        raise FilterSyntaxError(f"expected operator after {ident.value!r} at {tok.pos}")


def parse(expr: str) -> Expr:
    """Parse a filter string into an AST."""
    return _Parser(tokenize(expr)).parse()
