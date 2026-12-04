"""Validation and conversion for equivalent ISBN-10 and ISBN-13 forms."""

import re


def _isbn13_check_digit(digits: str) -> str:
    weighted = sum(
        int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(digits)
    )
    return str(-weighted % 10)


def canonical_isbn(value: str | None) -> str | None:
    """Return the valid ISBN-13 identity, or None for a non-ISBN value."""
    if not value or not re.fullmatch(r"[0-9Xx\s-]+", value):
        return None
    digits = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]", digits):
        total = sum(
            (10 - index) * (10 if digit == "X" else int(digit))
            for index, digit in enumerate(digits)
        )
        if total % 11 == 0:
            prefix = "978" + digits[:9]
            return prefix + _isbn13_check_digit(prefix)
    if re.fullmatch(r"97[89][0-9]{10}", digits):
        if digits[-1] == _isbn13_check_digit(digits[:12]):
            return digits
    return None


def equivalent_isbns(value: str | None) -> tuple[str, ...]:
    """Return the ISBN-13 and, when it exists, its ISBN-10 alias."""
    isbn13 = canonical_isbn(value)
    if isbn13 is None:
        return ()
    if not isbn13.startswith("978"):
        return (isbn13,)
    body = isbn13[3:12]
    digit = -sum((10 - index) * int(ch) for index, ch in enumerate(body)) % 11
    return isbn13, body + ("X" if digit == 10 else str(digit))
