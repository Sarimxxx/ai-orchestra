import pytest

from deporder import ParseError, build_levels, build_order, parse
from deporder.cli import main


def test_chain():
    graph = parse("app: lib\nlib: core\n")
    assert build_order(graph) == ["core", "lib", "app"]
    assert build_levels(graph) == [["core"], ["lib"], ["app"]]


def test_repeats_merge():
    graph = parse("a: b\na: c b\n")
    assert graph.deps("a") == ["b", "c"]
    assert graph.dependents("b") == ["a"]


def test_parse_errors():
    with pytest.raises(ParseError) as info:
        parse("ok: x\nno colon here\n", source="deps.txt")
    assert str(info.value) == "deps.txt:2: expected 'target: dependencies'"
    with pytest.raises(ParseError, match="bad name"):
        parse("a: b$\n")


def test_cli(tmp_path, capsys):
    path = tmp_path / "deps.txt"
    path.write_text("# demo\napp: lib\nlib:\n", encoding="utf-8")
    assert main([str(path)]) == 0
    assert capsys.readouterr().out.split() == ["lib", "app"]
    path.write_text("broken\n", encoding="utf-8")
    assert main([str(path)]) == 1
    assert capsys.readouterr().err.startswith("error: ")
