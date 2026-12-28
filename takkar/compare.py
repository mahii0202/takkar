"""Is version B really better than version A on the same calls?"""
from math import comb


def compare(before, after):
    """Lists of True/False for the same calls, in the same order. Exact McNemar test."""
    if len(before) != len(after):
        raise ValueError("Both runs must contain the same calls")
    fixed = sum(a and not b for b, a in zip(before, after))
    broke = sum(b and not a for b, a in zip(before, after))
    n = fixed + broke
    tail = sum(comb(n, i) for i in range(min(fixed, broke) + 1)) / 2 ** n
    return {"fixed": fixed, "broke": broke, "p_value": round(min(1.0, 2 * tail), 4)}
