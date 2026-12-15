import pytest

from deporder import CycleError, build_levels, build_order, parse
from deporder.cli import main

SPEC = """
app: web cli
web: http core
cli: core args
http: core
docs:
args:
core:
"""


def test_ready_nodes_come_out_alphabetically():
    graph = parse(SPEC)
    assert build_order(graph) == ["args", "core", "cli", "docs", "http", "web", "app"]


def test_order_does_not_depend_on_declaration_order():
    shuffled = "\n".join(reversed(SPEC.strip().splitlines()))
    assert build_order(parse(shuffled)) == build_order(parse(SPEC))


def test_levels_are_sorted():
    assert build_levels(parse(SPEC)) == [
        ["args", "core", "docs"],
        ["cli", "http"],
        ["web"],
        ["app"],
    ]


@pytest.mark.parametrize("fn", [build_order, build_levels])
def test_cycle_is_reported(fn):
    graph = parse("c: a\nb: c\na: b\nd:\ne: d\n")
    with pytest.raises(CycleError) as info:
        fn(graph)
    assert isinstance(info.value, ValueError)
    assert info.value.cycle == ["a", "b", "c"]
    assert str(info.value) == "dependency cycle: a -> b -> c -> a"


@pytest.mark.parametrize("fn", [build_order, build_levels])
def test_self_dependency(fn):
    with pytest.raises(CycleError) as info:
        fn(parse("lib: lib\napp: lib\n"))
    assert info.value.cycle == ["lib"]
    assert str(info.value) == "dependency cycle: lib -> lib"


@pytest.mark.parametrize("fn", [build_order, build_levels])
def test_smallest_node_on_any_cycle(fn):
    # 'a' depends on the cycle but is not on it; two separate cycles exist.
    graph = parse("a: c\nc: d\nd: c\nx: y\ny: x\n")
    with pytest.raises(CycleError) as info:
        fn(graph)
    assert info.value.cycle == ["c", "d"]


def test_cli_cycle_exit_code(tmp_path, capsys):
    path = tmp_path / "deps.txt"
    path.write_text("a: b\nb: a\n", encoding="utf-8")
    assert main([str(path)]) == 2
    captured = capsys.readouterr()
    assert captured.err.strip() == "error: dependency cycle: a -> b -> a"
    assert captured.out == ""
    assert main(["--levels", str(path)]) == 2
    assert "dependency cycle" in capsys.readouterr().err


def test_cli_levels(tmp_path, capsys):
    path = tmp_path / "deps.txt"
    path.write_text(SPEC, encoding="utf-8")
    assert main(["--levels", str(path)]) == 0
    assert capsys.readouterr().out.splitlines() == ["args core docs", "cli http", "web", "app"]
