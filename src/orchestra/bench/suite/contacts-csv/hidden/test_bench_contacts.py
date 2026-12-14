import importlib

import pytest

from contacts import AddressBook, Contact

TRICKY = [
    Contact('Smith, "Jo"', "jo@example.com", "+1 555"),
    Contact("Ёлкина Мария", "maria@example.ru", ""),
    Contact("Line\nBreak", "lb@example.com", "1"),
]


def test_csv_module_exists():
    importlib.import_module("contacts.csv_io")


def test_round_trip(tmp_path):
    book = AddressBook()
    for contact in TRICKY:
        book.add(contact)
    path = tmp_path / "c.csv"
    book.export_csv(path)
    assert path.read_bytes().decode("utf-8").splitlines()[0] == "name,email,phone"
    loaded = AddressBook.import_csv(path)
    assert list(loaded) == list(book)


def test_bom_is_accepted(tmp_path):
    path = tmp_path / "bom.csv"
    path.write_bytes("﻿name,email,phone\r\nAnn,ann@example.com,42\r\n".encode())
    book = AddressBook.import_csv(path)
    assert book.find("ann@example.com") == Contact("Ann", "ann@example.com", "42")


def test_missing_email(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("name,email,phone\nAnn,,1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        AddressBook.import_csv(path)


def test_duplicate_email(tmp_path):
    path = tmp_path / "dup.csv"
    path.write_text("name,email,phone\nA,a@x.org,\nB,A@X.org,\n", encoding="utf-8")
    with pytest.raises(ValueError):
        AddressBook.import_csv(path)
