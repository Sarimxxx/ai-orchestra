from mdtoc import find_headings, render_toc, slugify, update

DOC = """\
# Title

## Install

## Usage

### Options
"""


def test_slugify():
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("  snake_case and-dash ") == "snake_case-and-dash"


def test_find_simple_headings():
    assert [(h.level, h.text) for h in find_headings(DOC)] == [
        (1, "Title"),
        (2, "Install"),
        (2, "Usage"),
        (3, "Options"),
    ]


def test_update_without_markers_is_unchanged():
    assert update(DOC) == DOC


def test_update_inserts_between_markers():
    text = "# T\n\n<!-- toc -->\nold\n<!-- tocstop -->\n\n## A\n"
    result = update(text)
    assert "old" not in result
    assert "[A](#a)" in result
    assert result.endswith("<!-- tocstop -->\n\n## A\n")
