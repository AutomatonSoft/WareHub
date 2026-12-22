"""Accept only a bounded inert HTML subset without rewriting original product text."""
from html.parser import HTMLParser
from urllib.parse import urlsplit
import re


_TAGS = frozenset({
    "p", "br", "hr", "div", "span", "strong", "b", "em", "i", "u", "s", "sub", "sup",
    "ul", "ol", "li", "dl", "dt", "dd", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6",
    "table", "caption", "thead", "tbody", "tfoot", "tr", "td", "th", "a",
})
_VOID = frozenset({"br", "hr"})


def _safe_link(value):
    if not value or not value.isprintable() or any(char in value for char in '\\<>"\''):
        return False
    if value.startswith("#"):
        return bool(re.fullmatch(r"#[A-Za-z0-9_-]{1,64}", value))
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and bool(url.hostname) and url.port in (None, 443)
                and url.username is None and url.password is None)
    except ValueError:
        return False


class _OriginalHtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.open = []

    @staticmethod
    def forbidden(*_):
        raise ValueError("Original HTML contains unsupported markup; do not strip or replace it")

    handle_comment = forbidden
    handle_decl = forbidden
    unknown_decl = forbidden
    handle_pi = forbidden

    def handle_data(self, data):
        # Raw markup-like text emitted from an incomplete token is rejected.
        # Character/entity references are parsed separately and remain untouched.
        if "<" in data:
            self.forbidden()

    def handle_starttag(self, tag, attrs):
        if tag not in _TAGS or len(attrs) != len({key for key, _ in attrs}):
            self.forbidden()
        for key, value in attrs:
            if key == "href" and tag == "a" and _safe_link(value):
                continue
            if key in ("rowspan", "colspan") and tag in ("td", "th") and value and re.fullmatch(r"[1-9][0-9]?", value):
                continue
            self.forbidden()
        if tag not in _VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag not in _VOID:
            self.forbidden()
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.forbidden()


def require_safe_original_description(value: str) -> None:
    if (not isinstance(value, str) or not 0 < len(value) <= 20000 or not value.strip()
            or any(ord(char) < 32 and char not in "\r\n\t" for char in value)):
        raise ValueError("Explicit bounded original description required")
    if "<" not in value:
        return
    parser = _OriginalHtml()
    try:
        parser.feed(value)
        parser.close()
    except (AssertionError, RecursionError):
        parser.forbidden()
    if parser.open:
        parser.forbidden()
