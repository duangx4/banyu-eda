"""Strict scorer for the labelled synthetic path exercise. No model or EDA dependencies."""
from decimal import Decimal
import json
from math import isfinite


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON key')
    return obj


def parse(text):
    try:
        return json.loads(text, object_pairs_hook=_unique, parse_constant=reject_constant)
    except (TypeError, ValueError, RecursionError):
        return None


def reject_constant(value):
    raise ValueError(value)


def matches(key, actual, expected):
    if expected is None:
        return actual is None
    if key in ('length', 'width'):
        if type(actual) not in (int, float) or actual <= 0:
            return False
        if type(actual) is float and not isfinite(actual):
            return False
        return abs(Decimal(str(actual)) - Decimal(str(expected))) <= Decimal('0.001')
    return type(actual) is type(expected) and actual == expected


def score(answer, gold):
    valid_count = type(answer) is list and len(answer) == len(gold)
    rows = []
    false_claims = missed = 0
    for i, expected in enumerate(gold):
        item = answer[i] if type(answer) is list and i < len(answer) else None
        row = item if type(item) is dict else {}
        wrong = [k for k, v in expected.items() if k not in row or not matches(k, row[k], v)]
        if row.keys() - expected.keys():
            wrong.append('extra_fields')
        if not valid_count:
            wrong.append('answer_count')
        chain = expected['status'] == 'chain_found'
        claimed = row.get('status') == 'chain_found'
        false_claims += int(claimed and not chain)
        missed += int(chain and not claimed)
        rows.append(dict(index=i + 1, correct=not wrong, wrong=wrong))
    return dict(total=len(gold), correct=sum(row['correct'] for row in rows), rows=rows,
                decisions=sum(valid_count and 'decision' not in row['wrong'] for row in rows),
                falseClaims=false_claims, missed=missed, validCount=valid_count)
