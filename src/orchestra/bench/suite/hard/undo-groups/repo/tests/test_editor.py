import pytest

from textedit import Editor


def test_type_and_move():
    editor = Editor("hello")
    editor.type("!")
    editor.move(0)
    editor.type(">> ")
    assert editor.text == ">> hello!"
    assert editor.cursor == 3
    with pytest.raises(ValueError):
        editor.move(99)


def test_backspace_and_delete():
    editor = Editor("abc")
    editor.backspace()
    editor.move(0)
    editor.delete_forward()
    assert editor.text == "b"
    editor.backspace()  # at 0: nothing
    assert editor.text == "b"


def test_undo_redo_a_paste():
    editor = Editor("hello")
    editor.type(" world")
    assert editor.undo() is True
    assert editor.text == "hello"
    assert editor.redo() is True
    assert editor.text == "hello world"
    assert editor.redo() is False


def test_replace_all_text():
    editor = Editor("a-b-c")
    assert editor.replace_all("-", "--") == 2
    assert editor.text == "a--b--c"
    assert editor.cursor == len(editor.text)
