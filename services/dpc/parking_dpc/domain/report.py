"""The batch report of DPC lab 4 against its reference (O4.3): rows are matched by keys; counts and sums
must be equal (the same value of the same type), averages within a tolerance."""

import math
from typing import Any

INT_FIELDS = ("sessions", "total_minutes", "revenue_minor")
FLOAT_FIELDS = ("avg_minutes",)


def compare(
    report: list[dict[str, Any]], reference: list[dict[str, Any]], keys: list[str], tolerance: float
) -> list[str]:
    """Differences by keys (empty list = the report equals the reference)."""
    problems: list[str] = []
    left = {tuple(r[k] for k in keys): r for r in report}
    right = {tuple(r[k] for k in keys): r for r in reference}
    if len(left) != len(report) or len(right) != len(reference):
        problems.append("duplicate keys")
    for key in sorted(set(left) | set(right)):
        if key not in left:
            problems.append(f"{key}: missing in the report")
            continue
        if key not in right:
            problems.append(f"{key}: missing in the reference")
            continue
        a, b = left[key], right[key]
        for field in sorted(set(a) | set(b)):
            x, y = a.get(field), b.get(field)
            if type(x) is float and type(y) is float:  # averages: within the tolerance
                ok = math.isclose(x, y, rel_tol=tolerance, abs_tol=tolerance)
            else:  # keys, names, counts and sums: the same value of the same type
                ok = x == y and type(x) is type(y)
            if not ok:
                problems.append(f"{key}.{field}: report {x!r} != reference {y!r}")
    return problems
