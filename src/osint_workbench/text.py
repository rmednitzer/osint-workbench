import hashlib
import re
import unicodedata
from html.parser import HTMLParser

from .errors import WorkbenchError

# Elements that the rendering rules of the HTML standard set apart from the text around
# them: display block, list item and table caption, row and cell, and br. Every other
# element is inline, also an unknown one, so markup inside a word does not split it.
BLOCK_ELEMENTS = frozenset(
    """address article aside blockquote body br caption center dd details dialog dir div
    dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header hgroup hr html
    legend li listing main menu nav ol optgroup option p plaintext pre search section
    summary table tbody td tfoot th thead tr ul xmp""".split()
)


def digest(data: bytes | bytearray) -> str:
    return hashlib.sha256(data).hexdigest()


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "iframe", "object", "template"}:
            self.hidden += 1
        elif not self.hidden and tag in BLOCK_ELEMENTS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "iframe", "object", "template"} and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in BLOCK_ELEMENTS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_text(value: str) -> str:
    parser = _Text()
    parser.feed(value)
    # Normalization is extraction, not a prompt-injection defense.
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())


_JOIN = r"[.\-:+~\u2010-\u2015\u2212]"
_DIGIT_JOIN = r"[,/'\u2019]"


def evidence_span(text: str, proposed_quote: str) -> tuple[int, int, str]:
    """Return original-code-point offsets and the actual original quotation.

    Case folding can expand one character into several. A map preserves source
    coordinates; callers must store the returned literal, never the proposed one.
    Whitespace differences are accepted only between the proposed quote's tokens.
    """
    if not proposed_quote.strip() or len(text) > 1_000_000 or len(proposed_quote) > 10000:
        raise WorkbenchError("INVALID_EVIDENCE_QUOTE")
    folded, origins = [], []
    for index, char in enumerate(text):
        part = char.casefold()
        folded.append(part)
        origins.extend([index] * len(part))
    haystack = "".join(folded)
    pattern = r"\s+".join(re.escape(token.casefold()) for token in proposed_quote.split())
    # Prefer an occurrence that does not begin or end inside an identifier or version.
    whole = (
        rf"(?<!\w)(?<!\w{_JOIN})(?<!::)(?!(?<=\d{_DIGIT_JOIN})\d)(?:{pattern})"
        rf"(?!(?:::|{_JOIN})?\w)(?!(?<=\d){_DIGIT_JOIN}\d)"
    )
    match = re.search(whole, haystack) or re.search(pattern, haystack)
    if not match:
        raise WorkbenchError("EVIDENCE_NOT_FOUND")
    # Reject a match cutting through an expansion (e.g. one 's' within 'ß').
    if (match.start() and origins[match.start() - 1] == origins[match.start()]) or (
        match.end() < len(origins) and origins[match.end() - 1] == origins[match.end()]
    ):
        raise WorkbenchError("EVIDENCE_NOT_FOUND")
    start, end = origins[match.start()], origins[match.end() - 1] + 1
    return start, end, text[start:end]


# Letters and digits, with the characters that join the parts of a version, date, address
# or identifier. Some join only two digits, so "nginx/1.25" has two parts. An address can
# begin with "::".
_TOKEN = re.compile(r"(?:(?<!\w)::)?\w+(?:(?:::|[.\-:+~]|(?<=\d)[,/'\u2019](?=\d))\w+)*")
_DASHES = re.compile("[\u2012-\u2015\u2212]")
# NFKC would join these to a digit beside them: "10\u00b2" is not "102".
_SEPARATE_FORMS = ("<super>", "<sub>", "<fraction>", "<circle>", "<compat>", "<square>")


def _tokens(value: str) -> list[str]:
    parts: list[str] = []
    previous, previous_form = "", False
    for char in value:
        category = unicodedata.category(char)
        # Drop what a reader does not see, and a mark on a digit: they split a number that
        # still looks like one. A mark on a letter can be a part of that letter.
        if (
            category == "Cf"
            or (category == "Cc" and not char.isspace())
            or (
                category in ("Mn", "Me") and (previous.isdigit() or not unicodedata.combining(char))
            )
        ):
            continue
        form = unicodedata.decomposition(char).startswith(_SEPARATE_FORMS)
        if (form and previous.isdigit()) or (previous_form and char.isdigit()):
            parts.append(" ")
        parts.append(char)
        previous, previous_form = char, form
    value = unicodedata.normalize("NFKC", "".join(parts))
    value = unicodedata.normalize("NFKC", value.casefold())
    # U+2010 is a hyphen by name. NFKC also maps the non-breaking hyphen to it.
    return _TOKEN.findall(value.replace("\u2010", "-"))


def _numeric(tokens: list[str]) -> set[str]:
    return {token for token in tokens if any(char.isdigit() for char in token)}


def _whole_tokens(before: str, quote: str, after: str) -> set[str]:
    """Tokens with a digit in quote, without one that continues before or after it."""
    tokens = _tokens(quote)
    # An edge cuts a token if the text has other tokens when it is split there.
    cut_start = _tokens(before) + tokens != _tokens(before + quote)
    cut_end = tokens + _tokens(after) != _tokens(quote + after)
    return _numeric(tokens[cut_start : len(tokens) - cut_end])


def numbers_quoted(text: str, start: int, end: int, values: list[str]) -> bool:
    """Whether text[start:end] holds each number, date, version and identifier of values.

    It compares whole tokens, so "1.2" is not in "1.2.3". A quotation can begin or end
    inside a token of the text. Such a part does not count: it names something that the
    source does not. This shows that a token occurs, not that it supports the claim.
    """
    left, right = start, end
    while left and not text[left - 1].isspace():
        left -= 1
    while right < len(text) and not text[right].isspace():
        right += 1
    parts = text[left:start], text[start:end], text[end:right]
    # In a source a dash can be a hyphen of an identifier or the "to" of a range.
    quoted = _whole_tokens(*parts) | _whole_tokens(*(_DASHES.sub("-", part) for part in parts))
    return all(_numeric(_tokens(_DASHES.sub("-", value))) <= quoted for value in values)


def chunks(text: str, size: int = 1800, overlap: int = 150) -> list[dict]:
    """A versioned character chunker; does not claim token-aware chunking."""
    if not 32 <= size <= 20000 or not 0 <= overlap < size:
        raise WorkbenchError("INVALID_CHUNK_CONFIG")
    result = []
    for start in range(0, len(text), size - overlap):
        end = min(start + size, len(text))
        content = text[start:end]
        result.append(
            {
                "start": start,
                "end": end,
                "text": content,
                "sha256": digest(content.encode()),
                "chunker": "characters/1",
            }
        )
        if end == len(text):
            break
    return result
