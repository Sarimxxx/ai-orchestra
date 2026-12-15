import pytest

from minirouter import NotFound, Router


def home():
    return "home"


def user(id):
    return f"user {id}"


def test_static_and_int():
    router = Router()
    router.add("GET", "/", home)
    router.add("GET", "/users/{id:int}", user)
    assert router.resolve("GET", "/").handler is home
    match = router.resolve("get", "/users/7")
    assert match.handler is user
    assert match.params == {"id": 7}


def test_not_found():
    router = Router()
    router.add("GET", "/users/{id:int}", user)
    with pytest.raises(NotFound):
        router.resolve("GET", "/users/abc")


def test_bad_patterns():
    router = Router()
    for bad in ("users", "/a/{x:float}", "/a/{x}/{x}"):
        with pytest.raises(ValueError):
            router.add("GET", bad, home)


def test_decorator():
    router = Router()

    @router.route(["GET", "POST"], "/items/{slug:slug}")
    def item(slug):
        return slug

    assert router.resolve("POST", "/items/red-hat").params == {"slug": "red-hat"}
