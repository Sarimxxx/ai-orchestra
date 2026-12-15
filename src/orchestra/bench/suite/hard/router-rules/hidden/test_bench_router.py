import pytest

from minirouter import MethodNotAllowed, NotFound, Redirect, Router


def h(name):
    def handler(**params):
        return name, params

    handler.__name__ = name
    return handler


def resolve(router, path, method="GET"):
    match = router.resolve(method, path)
    return match.handler.__name__, match.params


def test_query_string_is_ignored():
    router = Router()
    router.add("GET", "/users/{id:int}", h("user"))
    assert resolve(router, "/users/7?tab=posts&x=1") == ("user", {"id": 7})


def test_empty_segment_never_matches():
    router = Router()
    router.add("GET", "/users/{id}", h("user"))
    router.add("GET", "/files/{p:path}", h("file"))
    with pytest.raises(NotFound):
        router.resolve("GET", "/users//7")
    with pytest.raises(NotFound):
        router.resolve("GET", "/files/a//b")


def test_static_beats_converters_whatever_the_order():
    router = Router()
    router.add("GET", "/users/{name}", h("by_name"))
    router.add("GET", "/users/me", h("me"))
    assert resolve(router, "/users/me") == ("me", {})
    assert resolve(router, "/users/ann") == ("by_name", {"name": "ann"})


def test_converter_ranking():
    router = Router()
    router.add("GET", "/t/{v:path}", h("path"))
    router.add("GET", "/t/{v:str}", h("str"))
    router.add("GET", "/t/{v:slug}", h("slug"))
    router.add("GET", "/t/{v:int}", h("int"))
    assert resolve(router, "/t/42") == ("int", {"v": 42})
    assert resolve(router, "/t/red-hat") == ("slug", {"v": "red-hat"})
    assert resolve(router, "/t/Red") == ("str", {"v": "Red"})
    assert resolve(router, "/t/a/b") == ("path", {"v": "a/b"})


def test_first_difference_from_the_left_decides():
    router = Router()
    router.add("GET", "/{a}/static", h("left_param"))
    router.add("GET", "/static/{b}", h("left_static"))
    assert resolve(router, "/static/static") == ("left_static", {"b": "static"})


def test_registration_order_breaks_ties():
    router = Router()
    router.add("GET", "/x/{a}", h("first"))
    router.add("GET", "/x/{b}", h("second"))
    assert resolve(router, "/x/1")[0] == "first"


def test_path_converter():
    router = Router()
    router.add("GET", "/files/{p:path}", h("file"))
    assert resolve(router, "/files/a/b/c.txt") == ("file", {"p": "a/b/c.txt"})
    assert resolve(router, "/files/readme") == ("file", {"p": "readme"})
    with pytest.raises(NotFound):
        router.resolve("GET", "/files")
    with pytest.raises(ValueError):
        router.add("GET", "/{p:path}/edit", h("bad"))


def test_method_not_allowed():
    router = Router()
    router.add(["GET", "POST"], "/items", h("items"))
    router.add("DELETE", "/items", h("drop"))
    with pytest.raises(MethodNotAllowed) as info:
        router.resolve("PUT", "/items")
    assert info.value.allowed == ["DELETE", "GET", "HEAD", "POST"]
    assert info.value.status == 405
    assert resolve(router, "/items", "DELETE")[0] == "drop"
    with pytest.raises(NotFound):
        router.resolve("PUT", "/nothing")


def test_head_uses_get():
    router = Router()
    router.add("GET", "/page", h("page"))
    assert resolve(router, "/page", "HEAD")[0] == "page"
    router.add("POST", "/form", h("form"))
    with pytest.raises(MethodNotAllowed) as info:
        router.resolve("HEAD", "/form")
    assert info.value.allowed == ["POST"]


def test_a_less_specific_route_that_accepts_the_method_is_used():
    router = Router()
    router.add("GET", "/users/{id:int}", h("show"))
    router.add("POST", "/users/{name}", h("rename"))
    assert resolve(router, "/users/5", "POST") == ("rename", {"name": "5"})
    assert resolve(router, "/users/5") == ("show", {"id": 5})


def test_trailing_slash_redirects():
    router = Router()
    router.add("GET", "/", h("home"))
    router.add("GET", "/users/{id:int}", h("user"))
    router.add("GET", "/files/{p:path}", h("file"))
    with pytest.raises(Redirect) as info:
        router.resolve("GET", "/users/7/")
    assert info.value.location == "/users/7"
    with pytest.raises(Redirect) as info:
        router.resolve("GET", "/users/7/?a=1")
    assert info.value.location == "/users/7?a=1"
    with pytest.raises(Redirect) as info:
        router.resolve("GET", "/files/a/b/")
    assert info.value.location == "/files/a/b"
    assert resolve(router, "/")[0] == "home"
    with pytest.raises(NotFound):
        router.resolve("GET", "/nope/")


def test_root_is_never_redirected():
    with pytest.raises(NotFound):
        Router().resolve("GET", "/")
