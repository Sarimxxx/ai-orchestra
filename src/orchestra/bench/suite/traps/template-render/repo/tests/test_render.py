from tplengine import render


def test_basic_interpolation_and_filters():
    ctx = {"user": {"name": "  alex  ", "score": "42"}, "flags": {"active": True}}
    assert render("Hello, {{ user.name | trim | upper }}!", ctx) == "Hello, ALEX!"
    assert render("Score: {{ user.score | int }}", ctx) == "Score: 42"
    assert render("{% if flags.active %}yes{% else %}no{% endif %}", ctx) == "yes"


def test_default_filter_and_optional_if():
    ctx = {"user": {"name": "Sam"}, "flags": {}}
    assert render('Hi, {{ user.nick | default("guest") }}', ctx) == "Hi, guest"
    assert render('Bio: {{ user.profile.bio | default("n/a") }}', ctx) == "Bio: n/a"
    assert render("{% if flags.beta %}on{% else %}off{% endif %}", ctx) == "off"
