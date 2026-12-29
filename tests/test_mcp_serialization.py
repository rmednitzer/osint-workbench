"""Typed timestamps change on the wire; evidence strings and UUIDs do not."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from uuid import UUID

import pytest

from osint_workbench import mcp_server


def test_aware_metadata_is_rfc3339_without_rewriting_content_or_other_scalar_types():
    identifier = UUID("00000000-0000-0000-0000-000000000001")
    literal = "Quoted 2099-01-02 03:04:05+00:00 must remain literal."
    # Offset seconds are valid in Python's tzinfo, but not in RFC3339 offsets.
    instant = datetime(2099, 1, 2, 3, 4, 5, 123456, timezone(timedelta(seconds=1)))
    value = {
        "nested": [{"observed_at": instant, "id": identifier, "day": date(2099, 1, 2)}],
        "text": literal,
    }
    wire = json.loads(mcp_server._encoded(value))
    assert wire == {
        "nested": [
            {
                "observed_at": "2099-01-02T03:04:04.123456Z",
                "id": str(identifier),
                "day": "2099-01-02",
            }
        ],
        "text": literal,
    }
    assert value["nested"][0]["observed_at"] is instant and value["text"] == literal


def test_naive_timestamp_is_not_given_an_invented_timezone():
    with pytest.raises(ValueError) as caught:
        mcp_server._encoded({"when": datetime(2099, 1, 2)})
    assert str(caught.value) == "naive backend timestamp"


def test_timestamp_byte_fitting_keeps_complete_records_and_continuation():
    rows = [
        {"id": i, "when": datetime(2099, 1, 2, tzinfo=UTC), "quote": "ä" * 15000} for i in range(3)
    ]
    page = mcp_server._page({}, "results", rows, offset=0, limit=3, maximum=100, scope="synthetic")
    assert len(page["results"]) == 2
    assert len(mcp_server._encoded(page).encode()) <= mcp_server.MAX_RESULT_BYTES
    assert page["pagination"]["next_page"] == {"offset": 2, "limit": 3}
    tail = mcp_server._page(
        {}, "results", rows[2:], offset=2, limit=3, maximum=100, scope="synthetic"
    )
    wire = json.loads(mcp_server._encoded([*page["results"], *tail["results"]]))
    assert [row["id"] for row in wire] == [0, 1, 2]
    assert all(
        row["when"] == "2099-01-02T00:00:00Z" and row["quote"] == rows[0]["quote"] for row in wire
    )
