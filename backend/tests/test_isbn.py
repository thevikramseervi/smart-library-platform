"""ISBN conversion preserves the identity and validates check digits."""

from app.core.isbn import canonical_isbn, equivalent_isbns


def test_isbn_equivalents() -> None:
    assert canonical_isbn("0-306-40615-2") == "9780306406157"
    assert equivalent_isbns("978-0-8044-2957-3") == ("9780804429573", "080442957X")
    assert canonical_isbn("0 8044 2957 x") == "9780804429573"
    assert equivalent_isbns("9791090636071") == ("9791090636071",)
    assert equivalent_isbns("0306406153") == ()
    assert equivalent_isbns("9780306406156") == ()
