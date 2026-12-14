from collections.abc import Iterator

from contacts import csv_io
from contacts.model import Contact


class AddressBook:
    def __init__(self) -> None:
        self._by_email: dict[str, Contact] = {}

    def add(self, contact: Contact) -> None:
        key = contact.email.lower()
        if not key:
            raise ValueError("a contact needs an email")
        if key in self._by_email:
            raise ValueError(f"duplicate email: {contact.email}")
        self._by_email[key] = contact

    def find(self, email: str) -> Contact | None:
        return self._by_email.get(email.lower())

    def __len__(self) -> int:
        return len(self._by_email)

    def __iter__(self) -> Iterator[Contact]:
        return iter(sorted(self._by_email.values(), key=lambda c: (c.name, c.email)))

    def export_csv(self, path) -> None:
        csv_io.write_contacts(self, path)

    @classmethod
    def import_csv(cls, path) -> "AddressBook":
        book = cls()
        for contact in csv_io.read_contacts(path):
            book.add(contact)
        return book
