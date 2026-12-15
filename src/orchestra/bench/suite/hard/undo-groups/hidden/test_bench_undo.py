from textedit import Editor


def keys(editor, text):
    for char in text:
        editor.type(char)


def undo_all(editor):
    states = [editor.text]
    while editor.undo():
        states.append(editor.text)
    return states


def test_typing_groups_end_after_a_space():
    editor = Editor()
    keys(editor, "ab cd")
    assert undo_all(editor) == ["ab cd", "ab ", ""]


def test_newline_ends_a_group_and_belongs_to_it():
    editor = Editor()
    keys(editor, "hi\nyo")
    assert undo_all(editor) == ["hi\nyo", "hi\n", ""]


def test_pasting_is_its_own_step_and_does_not_join():
    editor = Editor()
    keys(editor, "ab")
    editor.type("XYZ")
    keys(editor, "cd")
    assert undo_all(editor) == ["abXYZcd", "abXYZ", "ab", ""]


def test_moving_the_cursor_ends_a_group_even_without_moving():
    editor = Editor()
    keys(editor, "ab")
    editor.move(editor.cursor)
    keys(editor, "cd")
    assert undo_all(editor) == ["abcd", "ab", ""]


def test_backspaces_group():
    editor = Editor("hello world")
    for _ in range(5):
        editor.backspace()
    assert editor.text == "hello "
    assert editor.undo() is True
    assert editor.text == "hello world"
    assert editor.cursor == 11
    assert editor.undo() is False


def test_typing_and_backspace_do_not_mix():
    editor = Editor()
    keys(editor, "abc")
    editor.backspace()
    editor.backspace()
    keys(editor, "xy")
    assert undo_all(editor) == ["axy", "a", "abc", ""]


def test_delete_forward_is_one_step_each():
    editor = Editor("abc")
    editor.move(0)
    editor.delete_forward()
    editor.delete_forward()
    assert undo_all(editor) == ["c", "bc", "abc"]


def test_replace_all_is_one_step():
    editor = Editor("a.b.c.d")
    editor.move(1)
    assert editor.replace_all(".", ", ") == 3
    assert editor.text == "a, b, c, d"
    assert editor.undo() is True
    assert editor.text == "a.b.c.d"
    assert editor.cursor == 1
    assert editor.redo() is True
    assert editor.text == "a, b, c, d"
    assert editor.cursor == len(editor.text)


def test_replace_all_without_match_records_nothing():
    editor = Editor("abc")
    editor.type("!")
    assert editor.replace_all("zz", "y") == 0
    assert undo_all(editor) == ["abc!", "abc"]


def test_backspace_at_start_records_nothing():
    editor = Editor("ab")
    editor.type("c")
    editor.move(0)
    editor.backspace()
    assert undo_all(editor) == ["abc", "ab"]


def test_cursor_after_undo_and_redo():
    editor = Editor("one two")
    editor.move(3)
    keys(editor, "xy")
    assert editor.cursor == 5
    editor.undo()
    assert editor.cursor == 3
    editor.redo()
    assert editor.text == "onexy two"
    assert editor.cursor == 5


def test_undo_and_redo_end_groups():
    editor = Editor()
    keys(editor, "ab")
    editor.undo()
    keys(editor, "c")
    editor.redo()  # nothing to redo: a new step cleared it
    keys(editor, "d")
    assert undo_all(editor) == ["cd", "c", ""]


def test_a_new_step_clears_redo():
    editor = Editor("x")
    editor.type("AAA")
    editor.type("BBB")
    editor.undo()
    editor.type("CCC")
    assert editor.redo() is False
    assert editor.text == "xAAACCC"


def test_redo_after_several_undos():
    editor = Editor()
    editor.type("one")
    editor.type("two")
    editor.type("three")
    editor.undo()
    editor.undo()
    assert editor.redo() is True
    assert editor.redo() is True
    assert editor.redo() is False
    assert editor.text == "onetwothree"


def test_history_limit_forgets_the_oldest():
    editor = Editor("", history_limit=3)
    for word in ("a", "bb", "cc", "dd", "ee"):
        editor.type(word) if len(word) > 1 else keys(editor, word)
    assert undo_all(editor) == ["abbccddee", "abbccdd", "abbcc", "abb"]
