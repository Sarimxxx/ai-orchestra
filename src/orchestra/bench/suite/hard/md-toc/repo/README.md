# mdtoc

Generates a table of contents (TOC) for a Markdown document and keeps it up to date
between the markers `<!-- toc -->` and `<!-- tocstop -->`.

## Headings

`find_headings(text)` returns the headings of a document in order:

1. **ATX headings**: up to three spaces, then 1 to 6 `#`, then a space or the end of the
   line. An optional closing run of `#` (after a space) is removed, as is surrounding
   whitespace. `#tag` (no space) and lines starting with seven `#` are not headings.
2. **Setext headings**: a line of text directly followed by a line made only of `=`
   (level 1) or only of `-` (level 2), indented by at most three spaces, trailing spaces
   allowed. The text line must not be blank and must not itself be a heading. A `---`
   line after a blank line is a horizontal rule, not a heading.
3. Nothing inside a fenced code block is a heading. A fence is a line starting (after up
   to three spaces) with at least three backticks or tildes; the block ends at a line
   with at least as many of the same character and nothing else.
4. A heading that ends with `<!-- no-toc -->` is still a heading (the comment is not part
   of its text) but is left out of the table of contents.

Every heading gets an anchor slug (see `slug.py`). Slugs are numbered in document order
over **all** headings, including the title and `no-toc` headings, the way GitHub does it:
the second `Usage` is `usage-1`, the third `usage-2`.

## Table of contents

`render_toc(text, max_depth=6, include_title=False)` returns one line per heading:
`- [Text](#slug)`, indented by two spaces per level below the smallest level that appears
in the list. If the document's first heading is level 1 it is the title and is left out,
unless `include_title=True`. `max_depth=N` keeps the levels `m` to `m + N - 1`, where `m`
is the smallest level in the list. An empty list renders as an empty string.

`update(text)` replaces whatever is between the markers with the rendered list, surrounded
by blank lines; without both markers the text is returned unchanged.
