import re

from textutil.translit import TABLE


def slugify(text: str, max_length: int = 50) -> str:
    lowered = "".join(TABLE.get(char, char) for char in text.lower())
    slug = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    if len(slug) <= max_length:
        return slug
    cut = slug.rfind("-", 0, max_length + 1)
    return (slug[:cut] if cut > 0 else slug[:max_length]).strip("-")
