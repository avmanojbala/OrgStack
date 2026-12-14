import sqlite3

from app.migration import migrate_credentials, migrate_database
from security.credential_store import CLIENT_SECRET, MemoryCredentialStore


def test_database_copied_once_and_never_overwritten(tmp_path):
    old = tmp_path / "old.sqlite3"
    old.write_text("old")
    new = tmp_path / "new" / "orgstack.sqlite3"
    assert migrate_database(new, old) is True
    assert new.read_text() == "old"
    new.write_text("changed")
    assert migrate_database(new, old) is False
    assert new.read_text() == "changed"


def test_no_legacy_db_is_a_noop(tmp_path):
    assert migrate_database(tmp_path / "n.sqlite3", tmp_path / "missing.sqlite3") is False


def test_credentials_copied_not_overwritten(tmp_path):
    db = tmp_path / "x.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE orgs (id INTEGER PRIMARY KEY)")
        con.execute("INSERT INTO orgs (id) VALUES (1), (2)")
    old, new = MemoryCredentialStore(), MemoryCredentialStore()
    old.set(1, CLIENT_SECRET, "old1")
    old.set(2, CLIENT_SECRET, "old2")
    new.set(2, CLIENT_SECRET, "keep")
    assert migrate_credentials(db, new, old) == 1
    assert new.get(1, CLIENT_SECRET) == "old1"
    assert new.get(2, CLIENT_SECRET) == "keep"
    assert old.get(1, CLIENT_SECRET) == "old1"  # old entry left for rollback
