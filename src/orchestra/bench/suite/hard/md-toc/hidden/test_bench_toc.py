from mdtoc import find_headings, render_toc, update

DOC = """\
Project Title
=============

Intro text.

## Usage ##

```python
# not a heading
x = 1
```

~~~~
## also not a heading
~~~
### still inside the tilde fence
~~~~

Usage
-----

#tag is a paragraph
####### seven is a paragraph
    # indented four spaces: code, not a heading

   ### Indented three ###

## Internal notes <!-- no-toc -->

## Usage

Some text

---

## C# and F#
"""


def test_headings():
    assert [(h.level, h.text, h.line, h.in_toc) for h in find_headings(DOC)] == [
        (1, "Project Title", 1, True),
        (2, "Usage", 6, True),
        (2, "Usage", 19, True),
        (3, "Indented three", 26, True),
        (2, "Internal notes", 28, False),
        (2, "Usage", 30, True),
        (2, "C# and F#", 36, True),
    ]


def test_toc_skips_the_title_and_numbers_like_github():
    assert render_toc(DOC).splitlines() == [
        "- [Usage](#usage)",
        "- [Usage](#usage-1)",
        "  - [Indented three](#indented-three)",
        "- [Usage](#usage-2)",
        "- [C# and F#](#c-and-f)",
    ]


def test_include_title_and_max_depth():
    lines = render_toc(DOC, include_title=True, max_depth=2).splitlines()
    assert lines[0] == "- [Project Title](#project-title)"
    assert "  - [Usage](#usage)" in lines
    assert not any("Indented three" in line for line in lines)
    assert render_toc(DOC, max_depth=1).splitlines() == [
        "- [Usage](#usage)",
        "- [Usage](#usage-1)",
        "- [Usage](#usage-2)",
        "- [C# and F#](#c-and-f)",
    ]


def test_indent_is_relative_to_the_smallest_level():
    text = "### Deep\n\n#### Deeper\n\n### Again\n"
    assert render_toc(text).splitlines() == [
        "- [Deep](#deep)",
        "  - [Deeper](#deeper)",
        "- [Again](#again)",
    ]


def test_title_only_when_first_and_level_one():
    assert render_toc("## A\n\n# B\n").splitlines() == ["  - [A](#a)", "- [B](#b)"]
    assert render_toc("# Only the title\n") == ""
    assert render_toc("no headings at all\n") == ""


def test_setext_needs_a_text_line_directly_above():
    text = "Text\n\n---\n\nReal\n---\n"
    assert [(h.level, h.text) for h in find_headings(text)] == [(2, "Real")]


def test_closing_hashes_and_empty_heading():
    assert [h.text for h in find_headings("# A #\n## B ###   \n### C#\n#\n")] == [
        "A",
        "B",
        "C#",
        "",
    ]


def test_update_uses_the_rules():
    text = "# T\n\n<!-- toc -->\n<!-- tocstop -->\n\n```\n# x\n```\n\nA\n=\n"
    assert update(text) == (
        "# T\n\n<!-- toc -->\n\n- [A](#a)\n\n<!-- tocstop -->\n\n```\n# x\n```\n\nA\n=\n"
    )
