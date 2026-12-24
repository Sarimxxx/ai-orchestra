# safemark

Small HTML sanitizer and inline Markdown link renderer.

## Entry points

* `sanitize_html(raw: str) -> str`:
  * Removes `<script>...</script>` and `<style>...</style>` blocks completely.
  * Normalizes `<a ... href="...">label</a>` tags so only `href` is kept (plus `rel` for
    external links, see below), dropping event handlers such as `onclick` and other
    attributes.
* `render_inline(text: str) -> str`:
  * HTML-escapes plain text and converts `[label](url)` links into
    `<a href="...">label</a>`.

## URL safety (applies to both `sanitize_html` and `render_inline`)

1. Strip leading and trailing whitespace and ASCII control characters
   (`ord(c) <= 0x20` or `ord(c) == 0x7F`).
2. When checking the scheme, ignore ASCII control characters and whitespace inside the
   scheme prefix as well (for example `\tJaVa\nScRiPt:alert(1)` must be rejected) and
   compare schemes case-insensitively.
3. Allowed URLs:
   * `http://...` or `https://...` (external links)
   * `mailto:...`
   * relative paths starting with `/` (but **not** protocol-relative `//`)
   * fragment links starting with `#`
4. Any other URL (including `javascript:`, `data:`, `vbscript:`, `//evil.example`, or an
   empty string) **must** be replaced with `#`.
5. Every external link (`http://` or `https://`) **must** include
   `rel="noopener noreferrer"` on the rendered `<a>` tag. Non-external links (`mailto:`,
   `/...`, `#...`) do not get a `rel` attribute.
6. Attribute values are HTML-escaped with `html.escape(url, quote=True)`.
