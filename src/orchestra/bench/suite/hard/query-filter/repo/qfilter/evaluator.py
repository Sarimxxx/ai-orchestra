"""Evaluator for qfilter ASTs."""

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


def _eval_node(node: Expr, record: Mapping[str, Any]) -> bool | None:
    if isinstance(node, IsNull):
        val = _resolve(node.field, record)
        return (val is None) if not node.negated else (val is not None)
    if isinstance(node, Compare):
        left = _resolve(node.left, record)
        right = node.right.value
        if node.op == "=":
            return left == right
        if node.op == "!=":
            return left != right
        if node.op == "~":
            if not isinstance(left, str) or not isinstance(right, str):
                return False
            return re.search(right, left) is not None
        if node.op == "<":
            return left < right
        if node.op == "<=":
            return left <= right
        if node.op == ">":
            return left > right
        if node.op == ">=":
            return left >= right
        return False
    if isinstance(node, InList):
        left = _resolve(node.field, record)
        return left in node.values
    if isinstance(node, NotExpr):
        val = _eval_node(node.inner, record)
        return not val
    if isinstance(node, BinExpr):
        a = _eval_node(node.left, record)
        b = _eval_node(node.right, record)
        if node.op == "AND":
            return bool(a and b)
        return bool(a or b)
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
