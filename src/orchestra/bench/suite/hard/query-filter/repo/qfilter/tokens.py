"""Token definitions for qfilter."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class TokenKind(Enum):
    """Kinds of lexical tokens."""

    IDENT = "IDENT"
    STRING = "STRING"
    NUMBER = "NUMBER"
    BOOL = "BOOL"
    NULL = "NULL"
    AND = "AND"
    OR = "OR"
    NOT = "NOT"
    IS = "IS"
    IN = "IN"
    OP = "OP"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    COMMA = "COMMA"
    EOF = "EOF"


@dataclass(frozen=True)
class Token:
    """A single lexer token."""

    kind: TokenKind
    value: Any
    pos: int


KEYWORDS: dict[str, TokenKind] = {
    "and": TokenKind.AND,
    "or": TokenKind.OR,
    "not": TokenKind.NOT,
    "is": TokenKind.IS,
    "null": TokenKind.NULL,
    "in": TokenKind.IN,
    "true": TokenKind.BOOL,
    "false": TokenKind.BOOL,
}
