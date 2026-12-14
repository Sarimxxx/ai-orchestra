from textutil.slug import slugify


def test_ascii():
    assert slugify("Hello World") == "hello-world"
