"""A file we read but cannot name is not a file we cannot read. Found 2026-11-05: a readable PDF showed "We can't read
this type of file yet" only because code could not tell what kind of record it was."""

from services.api.routes.jobs import file_row


def _file(status: str) -> dict:
    return {"id": "F1", "name": "records.pdf", "format": "pdf", "status": status, "twin": None, "source": "upload",
            "kind": None, "trust": "not_started", "pages": None}


def test_a_readable_file_of_unknown_kind_is_not_called_unreadable():
    row = file_row(_file("unknown"))
    assert row["status"] == "look" and "can't read" not in row["note"] and "can read this file" in row["note"]


def test_a_file_that_really_cannot_be_read_still_says_so():
    row = file_row(_file("cannot_read"))
    assert row["status"] == "cannot" and row["note"] == "We can't read this type of file yet."
