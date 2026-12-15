"""Who a posting is for, beyond its role: which graduating class, and whether
it is an early program meant for first- and second-year students.

Business recruiting runs a year or more ahead of tech, and its early programs
(insight weeks, sophomore summer programs, discovery days) are the main way
in for underclassmen. They are easy to miss in a feed, so they are flagged.

Nothing is guessed: a class year is taken only from a list that states it or
a title that names it ("Class of 2029").
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

_CLASS_OF = re.compile(r"\bclass\s+of\s+(20\d\d)\b|\b(20\d\d)\s+(?:graduates|grads)\b", re.I)

# Deliberately narrower than "insight" or "fellowship" alone: "Consumer
# Insights Analyst" is not an insight week, "First Year Analyst" at a bank is
# a full-time graduate job, and most fellowships are for PhD students.
EARLY_INSIGHT = re.compile(
    r"\bsophomores?\b|\bfreshm[ae]n\b|\bfirst[\s-]?year\s+(students?|undergrad|intern)|"
    r"\binsight\s+(programs?|weeks?|days?|series|events?)\b|\bspring\s+weeks?\b|"
    r"\bearly\s+(id|insight|engagement)\b|\bemerging\s+leaders\b|\bpossibilities\b|"
    r"\bdiscovery\s+(programs?|days?)\b|\bscholars?\s+programs?\b|\bexplore\s+program\b",
    re.I,
)


def academic_year_end(today: date | None = None) -> int:
    """The calendar year the current academic year ends in: from August, the
    next one. In December 2026 that is 2027, so the class of 2027 are
    seniors and the class of 2029 sophomores."""
    today = today or datetime.now(UTC).date()
    return today.year + 1 if today.month >= 8 else today.year


def is_underclass(grad_year: int | None, today: date | None = None) -> bool:
    """A sophomore or younger: graduating two or more years after this one."""
    return grad_year is not None and grad_year >= academic_year_end(today) + 2


def class_years_in(title: str) -> list[int]:
    found: list[int] = []
    for a, b in _CLASS_OF.findall(title):
        year = int(a or b)
        if year not in found:
            found.append(year)
    return sorted(found)


def is_early_program(title: str, class_of: list[int] | None, today: date | None = None) -> bool:
    """Named as an early program, or open only to classes two or more years out."""
    if EARLY_INSIGHT.search(title):
        return True
    return bool(class_of) and all(is_underclass(y, today) for y in class_of)
