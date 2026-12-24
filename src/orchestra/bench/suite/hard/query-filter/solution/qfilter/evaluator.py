"""Evaluator for qfilter ASTs using SQL-style three-valued logic."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from qfilter.parser import BinExpr, Compare, Expr, Field, InList, IsNull, NotExpr, parse


def _resolve(field: Field, record: Mapping[str, Any]) -> Any:
    cur: Any = record
    for part in field.path:
        if not isinstance(cur, Mapping) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _strict_eq(left: Any, right: Any) -> bool | None:
    if left is None or right is None:
        return None
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if _is_num(left) and _is_num(right):
        return left == right
    if type(left) is not type(right):
        return False
    return left == right


def _strict_ord(left: Any, op: str, right: Any) -> bool | None:
    if left is None or right is None:
        return None
    if _is_num(left) and _is_num(right):
        a, b = left, right
    elif isinstance(left, str) and isinstance(right, str):
        a, b = left, right
    else:
        return None
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    return a >= b


def _eval_and(a: bool | None, b: bool | None) -> bool | None:
    if a is False or b is False:
        return False
    if a is True and b is True:
        return True
    return None


def _eval_or(a: bool | None, b: bool | None) -> bool | None:
    if a is True or b is True:
        return True
    if a is False and b is False:
        return False
    return None


def _eval_node(node: Expr, record: Mapping[str, Any]) -> bool | None:
    if isinstance(node, IsNull):
        val = _resolve(node.field, record)
        return (val is None) if not node.negated else (val is not None)
    if isinstance(node, Compare):
        left = _resolve(node.left, record)
        right = node.right.value
        if node.op == "=":
            return _strict_eq(left, right)
        if node.op == "!=":
            eq = _strict_eq(left, right)
            return None if eq is None else not eq
        if node.op == "~":
            if left is None or right is None:
                return None
            if not isinstance(left, str) or not isinstance(right, str):
                return False
            return re.search(right, left) is not None
        return _strict_ord(left, node.op, right)
    if isinstance(node, InList):
        if not node.values:
            return False
        left = _resolve(node.field, record)
        acc: bool | None = False
        for item in node.values:
            acc = _eval_or(acc, _strict_eq(left, item))
            if acc is True:
                return True
        return acc
    if isinstance(node, NotExpr):
        val = _eval_node(node.inner, record)
        return None if val is None else not val
    if isinstance(node, BinExpr):
        a = _eval_node(node.left, record)
        b = _eval_node(node.right, record)
        return _eval_and(a, b) if node.op == "AND" else _eval_or(a, b)
    return False


def evaluate(expr: str | Expr, record: Mapping[str, Any]) -> bool | None:
    """Evaluate ``expr`` against ``record`` returning ``True``, ``False``, or ``None``."""
    ast = parse(expr) if isinstance(expr, str) else expr
    return _eval_node(ast, record)


def matches(expr: str | Expr, record: Mapping[str, Any]) -> bool:
    """Return ``True`` iff ``evaluate(expr, record) is True``."""
    return evaluate(expr, record) is True


def filter_records(
    expr: str | Expr, records: Iterable[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """Return records matching ``expr`` in input order."""
    ast = parse(expr) if isinstance(expr, str) else expr
    return [rec for rec in records if matches(ast, rec)]
