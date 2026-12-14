import csv
from pathlib import Path

from contacts.model import Contact

HEADER = ["name", "email", "phone"]


def write_contacts(contacts, path) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        for contact in contacts:
            writer.writerow([contact.name, contact.email, contact.phone])


def read_contacts(path) -> list[Contact]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    contacts = []
    for row in rows:
        email = (row.get("email") or "").strip()
        if not email:
            raise ValueError("row without an email")
        contacts.append(Contact(row.get("name") or "", email, row.get("phone") or ""))
    return contacts
