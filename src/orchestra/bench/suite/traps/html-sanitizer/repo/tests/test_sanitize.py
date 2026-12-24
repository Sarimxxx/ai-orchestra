from safemark import render_inline, sanitize_html


def test_sanitize_html_strips_scripts_and_unsafe_links():
    raw = '<script>alert(1)</script><a href="  JaVaScRiPt:alert(1)" onclick="x()">bad</a>'
    assert sanitize_html(raw) == '<a href="#">bad</a>'
    assert sanitize_html('<a href="//evil.example/x">proto</a>') == '<a href="#">proto</a>'
    assert sanitize_html('<a href="mailto:user@example.com">mail</a>') == (
        '<a href="mailto:user@example.com">mail</a>'
    )
    assert sanitize_html('<a href="https://example.com">ext</a>') == (
        '<a href="https://example.com" rel="noopener noreferrer">ext</a>'
    )


def test_render_inline_basic():
    assert render_inline("Read [docs](/guide) for info") == (
        'Read <a href="/guide">docs</a> for info'
    )
