# textedit

The editing core of a small text editor: a buffer, a cursor and an undo history.

```python
editor = Editor("hello")
editor.move(5)
editor.type(" world")
editor.undo()          # back to "hello"
```

## Editing

* `move(pos)` puts the cursor at `pos` (0 ≤ pos ≤ len(text), else `ValueError`).
* `type(text)` inserts at the cursor and moves the cursor after the inserted text.
* `backspace()` deletes the character before the cursor; at position 0 it does nothing.
* `delete_forward()` deletes the character after the cursor; at the end it does nothing.
* `replace_all(old, new)` replaces every non-overlapping occurrence of `old`, left to
  right, and puts the cursor at the end of the text. It returns the number of
  replacements.

## Undo

1. Every call that changes the text is one undo *step*, except for the groups below. A
   call that changes nothing (a `backspace` at position 0, a `replace_all` without a
   match) records no step.
2. **Typing.** A `type` call of exactly one character joins the previous step when that
   step was also made of one-character `type` calls, the cursor has not been moved since,
   and the previous step does not end with a space or a newline. So typing `"ab cd"` key
   by key makes two steps: `"ab "` and `"cd"`.
3. **Backspace.** A `backspace` joins the previous step when that step was also made of
   backspaces and the cursor has not been moved since.
4. `move` (even to the current position), `undo` and `redo` end any group: the next edit
   starts a new step.
5. `replace_all` is a single step however many occurrences it replaces.
6. `undo()` reverts the last step and puts the cursor where it was before that step;
   `redo()` re-applies the last undone step and puts the cursor where it was after it.
   Both return `True` if they did something and `False` if there was nothing to do.
7. Any new step clears the redo history.
8. `Editor(text, history_limit=100)` keeps at most `history_limit` undo steps; when more
   are recorded, the oldest are forgotten.
