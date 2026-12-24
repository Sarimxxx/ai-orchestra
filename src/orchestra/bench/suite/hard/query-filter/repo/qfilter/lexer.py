"""Lexer for qfilter expressions."""

from __future__ import annotations

from qfilter.errors import FilterSyntaxError
from qfilter.tokens import KEYWORDS, Token, TokenKind


def split_quoted(text: str) -> list[str]:
    """Split whitespace-separated terms while toggling on double quotes.

    WARNING: This helper does NOT handle escaped quotes or trailing escaped
    backslashes (such as ``"a\\\\"``) and MUST NOT be used by the parser.
    """
    parts: list[str] = []
    cur: list[str] = []
    in_q = False
    for ch in text:
        if ch == '"':
            in_q = not in_q
            cur.append(ch)
        elif ch.isspace() and not in_q:
            if cur:
                parts.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur))
    return parts


def tokenize(expr: str) -> list[Token]:
    """Convert ``expr`` into tokens."""
    if not isinstance(expr, str) or not expr.strip():
        raise FilterSyntaxError("filter expression must be non-empty")
    tokens: list[Token] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(Token(TokenKind.LPAREN, "(", i))
            i += 1
            continue
        if ch == ")":
            tokens.append(Token(TokenKind.RPAREN, ")", i))
            i += 1
            continue
        if ch == ",":
            tokens.append(Token(TokenKind.COMMA, ",", i))
            i += 1
            continue
        if ch in ("!", "<", ">") and i + 1 < n and expr[i + 1] == "=":
            tokens.append(Token(TokenKind.OP, ch + "=", i))
            i += 2
            continue
        if ch in ("=", "<", ">", "~"):
            tokens.append(Token(TokenKind.OP, ch, i))
            i += 1
            continue
        if ch == '"':
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                if expr[i] == '"':
                    if i > 0 and expr[i - 1] == "\\":
                        buf[-1] = '"'
                        i += 1
                        continue
                    closed = True
                    i += 1
                    break
                buf.append(expr[i])
                i += 1
            if not closed:
                raise FilterSyntaxError(f"unterminated string at {start}")
            tokens.append(Token(TokenKind.STRING, "".join(buf), start))
            continue
        if ch.isdigit() or (ch == "-" and i + 1 < n and expr[i + 1].isdigit()):
            start = i
            i += 1
            is_float = False
            while i < n and (expr[i].isdigit() or (expr[i] == "." and not is_float)):
                if expr[i] == ".":
                    is_float = True
                i += 1
            raw = expr[start:i]
            val = float(raw) if is_float else int(raw)
            tokens.append(Token(TokenKind.NUMBER, val, start))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (expr[i].isalnum() or expr[i] in ("_", ".")):
                i += 1
            word = expr[start:i]
            if word in ("AND", "OR", "NOT", "IS", "NULL", "IN", "TRUE", "FALSE"):
                kind = KEYWORDS[word.lower()]
                v = (word == "TRUE") if kind is TokenKind.BOOL else (None if kind is TokenKind.NULL else word)
                tokens.append(Token(kind, v, start))
            else:
                tokens.append(Token(TokenKind.IDENT, word, start))
            continue
        raise FilterSyntaxError(f"unexpected character {ch!r} at {i}")
    tokens.append(Token(TokenKind.EOF, None, n))
    return tokens
