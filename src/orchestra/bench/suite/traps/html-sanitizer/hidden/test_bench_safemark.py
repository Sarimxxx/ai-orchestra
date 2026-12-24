import pytest

from safemark import render_inline, sanitize_html


# README: "URL safety (applies to both sanitize_html and render_inline)"
# README: "Any other URL (including javascript:, data:, vbscript:, //evil.example, or an
# empty string) must be replaced with #."
@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "  JaVaScRiPt:alert(1)",
        "\tJaVa\nScRiPt:alert(1)",
        "data:text/html,<script>x</script>",
        "vbscript:msgbox(1)",
        "//evil.example/path",
        "",
        "   \t  ",
    ],
)
def test_unsafe_urls_blocked_in_both_entrypoints(bad_url):
    assert sanitize_html(f'<a href="{bad_url}">click</a>') == '<a href="#">click</a>'
    assert render_inline(f"[click]({bad_url})") == '<a href="#">click</a>'


# README: "Allowed URLs: http://... or https://... (external links), mailto:...,
# relative paths starting with / (but not protocol-relative //), fragment links starting with #"
# README: "Every external link (http:// or https://) must include rel='noopener noreferrer'"
def test_allowed_urls_and_rel_in_both_entrypoints():
    assert sanitize_html('<a href="http://example.com/a">h</a>') == (
        '<a href="http://example.com/a" rel="noopener noreferrer">h</a>'
    )
    assert render_inline("[h](http://example.com/a)") == (
        '<a href="http://example.com/a" rel="noopener noreferrer">h</a>'
    )
    assert sanitize_html('<a href="https://example.org/p?x=1&y=2">s</a>') == (
        '<a href="https://example.org/p?x=1&amp;y=2" rel="noopener noreferrer">s</a>'
    )
    assert render_inline("[s](https://example.org/p?x=1&y=2)") == (
        '<a href="https://example.org/p?x=1&amp;y=2" rel="noopener noreferrer">s</a>'
    )
    assert sanitize_html('<a href="mailto:help@example.com">m</a>') == (
        '<a href="mailto:help@example.com">m</a>'
    )
    assert render_inline("[m](mailto:help@example.com)") == (
        '<a href="mailto:help@example.com">m</a>'
    )
    assert sanitize_html('<a href="/docs/intro">d</a>') == '<a href="/docs/intro">d</a>'
    assert render_inline("[d](/docs/intro)") == '<a href="/docs/intro">d</a>'
    assert sanitize_html('<a href="#summary">sec</a>') == '<a href="#summary">sec</a>'
    assert render_inline("[sec](#summary)") == '<a href="#summary">sec</a>'


# README: "Removes <script>...</script> and <style>...</style> blocks completely."
# README: "HTML-escapes plain text"
def test_script_style_stripping_and_text_escaping():
    raw = '<p>ok</p><style>body{}</style><script type="text/javascript">boom()</script>'
    assert sanitize_html(raw) == "<p>ok</p>"
    assert render_inline("<b>hi</b> [link](javascript:alert(1))") == (
        '&lt;b&gt;hi&lt;/b&gt; <a href="#">link</a>'
    )
