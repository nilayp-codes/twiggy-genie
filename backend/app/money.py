"""Amounts the way they are written in India: 2,310 and 1,23,456."""


def indian(amount: int) -> str:
    """The digits with Indian comma grouping (no currency sign)."""
    sign, digits = ("-", str(-amount)) if amount < 0 else ("", str(amount))
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return sign + ",".join(part for part in [head, *groups, tail] if part)
