"""Disposable feed parser process. Receives bytes, returns a bounded typed document list.

The list holds None for an entry that is refused alone: it has nothing to identify or to
store, or no document can hold its content.
"""

import calendar
import json
import sys
from datetime import UTC, datetime
from html.parser import HTMLParser
from io import BytesIO

from .contracts import DocumentInput, admit_document
from .errors import WorkbenchError
from .text import BLOCK_ELEMENTS, html_text

MAX_FEED = 10 * 1024 * 1024
MAX_RESULT = 16 * 1024 * 1024
# Says that the publisher gave no title. A title made from the text would look like theirs.
NO_TITLE = "[no title]"
# Block elements that feedparser's sanitizer is left to remove. Behind these obsolete tags
# the Python parser reads text, so comments and attribute values would be stored.
RAW_TEXT_ELEMENTS = frozenset({"plaintext", "xmp"})
HIDDEN_REGIONS = frozenset({"template", "iframe", "object"})


class _FeedRegions(HTMLParser):
    """Remove matched target spans without reserializing any retained markup."""

    # Recent stdlib parsers treat iframe as raw text. This feed-only pairing
    # policy must tokenize its nested targets, not pass them back to html_text.
    CDATA_CONTENT_ELEMENTS = tuple(
        tag for tag in HTMLParser.CDATA_CONTENT_ELEMENTS if tag not in HIDDEN_REGIONS
    )

    def __init__(self, value):
        super().__init__(convert_charrefs=False)
        self.value = value
        self.spans = []
        self.open = []
        self.line = 1
        self.line_start = 0

    def _position(self):
        line, column = self.getpos()
        while self.line < line:
            self.line_start = self.value.index("\n", self.line_start) + 1
            self.line += 1
        return self.line_start + column

    def handle_starttag(self, tag, attrs):
        if tag in HIDDEN_REGIONS:
            start = self._position()
            self.open.append((tag, len(self.spans), start))
            self.spans.append((start, start + len(self.get_starttag_text())))

    def handle_startendtag(self, tag, attrs):
        if tag in HIDDEN_REGIONS:
            start = self._position()
            self.spans.append((start, start + len(self.get_starttag_text())))

    def handle_endtag(self, tag):
        if tag not in HIDDEN_REGIONS:
            return
        end = self.value.index(">", self._position()) + 1
        self.spans.append((self._position(), end))
        if self.open and self.open[-1][0] == tag:
            _, first, start = self.open.pop()
            # Completed nested spans compact into their outer region. Every
            # discarded span is removed once; no sorting or repeated text copy.
            self.spans[first:] = [(start, end)]
        else:
            # Crossed target tags invalidate the open candidates, not later text.
            # Already completed inner regions remain excluded.
            self.open.clear()


def _feed_text(value):
    value = str(value)
    parser = _FeedRegions(value)
    parser.feed(value)
    parser.close()
    parts, end = [], 0
    for start, stop in parser.spans:
        parts.append(value[end:start])
        end = stop
    parts.append(value[end:])
    return html_text("".join(parts))


def _fields(entry) -> tuple[str, str, str]:
    """Identity, title and text of one entry. An empty string is a missing field."""
    title = _feed_text(entry.get("title", ""))
    content = entry.get("content") or []
    text = _feed_text(content[0].get("value", "")) if content else ""
    text = text or _feed_text(entry.get("summary", ""))
    return str(entry.get("id") or entry.get("link") or ""), title, text


def parse(raw: bytes, source_id: str) -> list[DocumentInput | None]:
    import feedparser
    from feedparser.sanitizer import _HTMLSanitizer

    # The sanitizer removes the tags that it does not know and joins the words around
    # them. Keep block elements for html_text and target regions for balanced
    # feed-only removal. Shared/static HTML extraction is unchanged.
    _HTMLSanitizer.acceptable_elements = _HTMLSanitizer.acceptable_elements | (
        (BLOCK_ELEMENTS - RAW_TEXT_ELEMENTS) | HIDDEN_REGIONS
    )
    if not isinstance(raw, bytes):
        raise WorkbenchError("FEED_PARSE_FAILED")
    if len(raw) > MAX_FEED:
        raise WorkbenchError("SOURCE_TOO_LARGE")
    # feedparser overloads strings/bytes as URLs or filenames. An in-memory
    # stream makes fetched content data even when it resembles another resource.
    parsed = feedparser.parse(BytesIO(raw))
    if not parsed.version or parsed.bozo:
        raise WorkbenchError("FEED_PARSE_FAILED")
    if len(parsed.entries) > 10000:
        raise WorkbenchError("FEED_ENTRY_LIMIT")
    entries = [(entry, *_fields(entry)) for entry in parsed.entries]
    offered = [bool(identity and (title or text)) for _, identity, title, text in entries]
    # A field that every entry lacks points at the feed or its provider, not at one
    # entry. So does a feed with no entry to offer. A successful run would hide that.
    if entries and not (
        any(offered) and all(any(row[field] for row in entries) for field in (1, 2, 3))
    ):
        raise WorkbenchError("FEED_INVALID_ENTRY")
    documents = []
    seen: dict[str, DocumentInput] = {}
    for (entry, identity, title, text), complete in zip(entries, offered, strict=True):
        if not complete:
            documents.append(None)
            continue
        published = None
        if entry.get("published_parsed"):
            try:
                published = datetime.fromtimestamp(calendar.timegm(entry.published_parsed), UTC)
            except (ValueError, OverflowError, OSError):
                raise WorkbenchError("FEED_INVALID_DATE") from None
        document = admit_document(
            source_id=source_id,
            external_id=identity,
            title=(title or NO_TITLE)[:2000],
            # A headline is all that some entries say, and it is the publisher's.
            text=text or title,
            published_at=published,
        )
        # Compare the fields that would be stored. A refusal never claims an identity.
        if document is not None:
            if identity in seen:
                if seen[identity] != document:
                    raise WorkbenchError("FEED_CONFLICTING_IDENTITY")
                continue
            seen[identity] = document
        documents.append(document)
    return documents


def main():
    try:
        import resource

        # These are process resource bounds, not a network/filesystem sandbox.
        resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024,) * 2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_RESULT,) * 2)
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
        documents = parse(sys.stdin.buffer.read(MAX_FEED + 1), sys.argv[1])
        result = json.dumps(
            [None if d is None else d.model_dump(mode="json") for d in documents]
        ).encode()
        if len(result) > MAX_RESULT:
            raise WorkbenchError("FEED_RESULT_LIMIT")
        sys.stdout.buffer.write(result)
    except WorkbenchError as exc:
        # Distinct bounded status, never parser exception text.
        sys.stdout.write(json.dumps({"error": exc.code}))
        raise SystemExit(1) from None
    except Exception:
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
