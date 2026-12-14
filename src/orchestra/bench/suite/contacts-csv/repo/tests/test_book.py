import pytest

from contacts import AddressBook, Contact


def test_duplicates_are_rejected():
    book = AddressBook()
    book.add(Contact("Ann", "ann@example.com"))
    with pytest.raises(ValueError):
        book.add(Contact("Ann B", "ANN@example.com"))
    assert len(book) == 1
