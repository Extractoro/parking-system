"""Parallel numerical integral of the C09 card (DPC lab 2).

O(t) = 16*Omax/T^4 * t^2 (T - t)^2 is the occupancy of a garage (cars) at hour t of a working day
[0; T], T = 14. Its integral over [a; b] is car-hours; car-hours times the tariff is the revenue.
The reference is the antiderivative F(b) - F(a), F(t) = C (T^2 t^3/3 - T t^4/2 + t^5/5), C = 16*Omax/T^4,
computed in exact rational arithmetic.

Scheme (O2.1): the n subintervals [0, n) are split into `workers` contiguous index ranges without gaps
or overlaps (`split`). Each process computes the weighted sum of its nodes in numpy blocks; node i of
the trapezoid / Simpson rule belongs to the range that contains i, the last node n to the last range,
so the end weights are counted exactly once. Every part starts after a barrier of `workers` parties,
so each part runs in its own process (PC-12). The sequential part: the split, the start of the pool,
pickling of one small Task per part and the sum of `workers` numbers in the main process.

The modes of the sum (O2.4): `local` - each part returns its own sum; `none` - every part adds the sum
of each small block to one shared double without a lock (`total.value += s`: read, add, write, so
concurrent updates get lost); `lock` - the same under the lock of the shared value.

Pure functions here; the process pool, the body of a part and the timing are in compute/pool.py. No random numbers: the
method is deterministic, the result does not depend on a seed or on the process number.
"""

from dataclasses import dataclass
from fractions import Fraction

import numpy as np

T = 14.0  # hours of the working day
OMAX = 81.0  # peak occupancy, cars: spots of the garage mall in the demo data (decision P16)
BLOCK = 1_000_000  # nodes per numpy block of the local mode
SHARED_BLOCK = 1_000  # nodes per shared update of the none / lock modes: many small updates
METHODS = ("midpoint", "trapezoid", "simpson")
MODES = ("none", "lock", "local")
ORDERS = ("forward", "reverse")


def coefficient(omax: float = OMAX) -> float:
    return 16.0 * omax / T**4


def occupancy(t: float, omax: float = OMAX) -> float:
    """O(t), cars at hour t."""
    return coefficient(omax) * (t * (T - t)) ** 2


def reference(a: float, b: float, omax: float = OMAX) -> float:
    """F(b) - F(a) in exact rational arithmetic, rounded once to float."""
    tt, c = Fraction(14), Fraction(16) * Fraction(omax) / Fraction(14) ** 4

    def antiderivative(t: Fraction) -> Fraction:
        return c * (tt**2 * t**3 / 3 - tt * t**4 / 2 + t**5 / 5)

    return float(antiderivative(Fraction(b)) - antiderivative(Fraction(a)))


def split(n: int, parts: int) -> list[tuple[int, int]]:
    """[0, n) -> `parts` contiguous ranges [lo, hi): no gaps, no overlaps, sizes differ by at most 1."""
    q, r = divmod(n, parts)
    ranges, lo = [], 0
    for k in range(parts):
        hi = lo + q + (1 if k < r else 0)
        ranges.append((lo, hi))
        lo = hi
    return ranges


@dataclass(frozen=True)
class Task:
    """Everything a part needs: a few numbers, pickled once per part (no arrays are sent)."""

    a: float
    b: float
    n: int
    method: str
    lo: int
    hi: int
    block: int
    order: str
    mode: str
    last: bool  # the last range also owns node n (empty ranges of n < workers must not add it again)


def _g(t: float) -> float:
    """(t (T - t))^2: O(t) without the constant factor C (it is applied once at the end)."""
    return (t * (T - t)) ** 2


def block_sum(task: Task, s: int, e: int) -> float:
    """Weighted sum of g over the nodes s..e-1 of the method, without the factors C and h."""
    h = (task.b - task.a) / task.n
    x = np.arange(s, e, dtype=np.float64)
    if task.method == "midpoint":
        x += 0.5
    x *= h
    x += task.a
    y = np.subtract(T, x)
    y *= x
    y *= y
    if task.method == "simpson":  # weights 2 (even node), 4 (odd node); the ends are fixed in part_sum
        return 2.0 * float(y.sum()) + 2.0 * float(y[(s + 1) % 2 :: 2].sum())
    return float(y.sum())


def end_terms(task: Task) -> float:
    """Corrections of the end nodes: node 0 has weight 1/2 (trapezoid) or 1 (Simpson) instead of 1 / 2,
    node n is in no range [lo, hi) and is added by the last part only."""
    if task.method == "midpoint":
        return 0.0
    extra = 0.0
    if task.lo == 0 and task.hi > 0:
        extra -= _g(task.a) / 2 if task.method == "trapezoid" else _g(task.a)
    if task.last:
        extra += _g(task.b) / 2 if task.method == "trapezoid" else _g(task.b)
    return extra


def sequential(a: float, b: float, n: int, method: str, omax: float = OMAX) -> float:
    """Plain Python loop over the nodes with explicit weights: the check of the parallel split (small n)."""
    h = (b - a) / n
    if method == "midpoint":
        s = sum(_g(a + (i + 0.5) * h) for i in range(n))
        return coefficient(omax) * h * s
    if method == "trapezoid":
        s = _g(a) / 2 + sum(_g(a + i * h) for i in range(1, n)) + _g(b) / 2
        return coefficient(omax) * h * s
    s = _g(a) + sum((4 if i % 2 else 2) * _g(a + i * h) for i in range(1, n)) + _g(b)
    return coefficient(omax) * h / 3 * s
