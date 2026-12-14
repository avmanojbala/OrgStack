"""Phase 6 tests: spec scrubbing, collections, environments, history, UI wiring."""

from __future__ import annotations

import json

import pytest

from app.main_window import MainWindow
from database.db import Database
from security.credential_store import MemoryCredentialStore
from services import spec_codec
from services.collection_service import CollectionError, CollectionService
from services.environment_service import EnvironmentService, EnvironmentValidationError, EnvVar
from services.history_service import HistoryService
from services.request_service import BEARER, RequestSpec
from ui.collections_panel import CollectionsPanel
from ui.environments_panel import EnvironmentsPanel
from ui.history_panel import HistoryPanel

SECRET = "00D5g000001AbCd!AQEAQsupersecretvalue"


@pytest.fixture()
def db(tmp_path):
    d = Database(tmp_path / "t.db")
    yield d
    d.close()


def _spec(**kw) -> RequestSpec:
    base = dict(
        method="POST",
        url=f"https://x.my.salesforce.com/services/data?access_token={SECRET}&q=1",
        headers=[(True, "Authorization", f"Bearer {SECRET}"), (True, "X-Ok", "fine")],
        params=[(True, "client_secret", SECRET), (True, "limit", "5")],
        auth_type=BEARER,
        bearer_token=SECRET,
        body_type="JSON",
        body_text=json.dumps({"password": SECRET, "name": "Acme", "nested": {"token": SECRET}}),
    )
    base.update(kw)
    return RequestSpec(**base)


# -- spec codec ------------------------------------------------------------------
def test_sanitize_strips_all_literal_secrets():
    text = spec_codec.dumps(_spec())
    assert SECRET not in text
    s = spec_codec.loads(text)
    assert s.headers[1] == (True, "X-Ok", "fine") and s.params[1][2] == "5"
    assert json.loads(s.body_text)["name"] == "Acme"
    assert "q=1" in s.url


def test_variable_references_are_kept():
    s = spec_codec.loads(spec_codec.dumps(_spec(bearer_token="{{access_token}}",
                                                headers=[(True, "Authorization", "Bearer {{access_token}}")])))
    assert s.bearer_token == "{{access_token}}"
    assert s.headers[0][2] == "Bearer {{access_token}}"


def test_loads_is_tolerant():
    assert spec_codec.loads("not json").method == "GET"
    assert spec_codec.loads('{"method": "PUT", "bogus": 1}').method == "PUT"


# -- collections -----------------------------------------------------------------
def test_collection_crud_cascade_duplicate(db):
    svc = CollectionService(db)
    c = svc.create_collection("Accounts")
    f = svc.create_folder("Queries", c)
    r = svc.save_request("List", f, _spec())
    assert svc.load_spec(r).method == "POST"
    assert SECRET not in db.conn.execute("SELECT spec FROM items WHERE id=?", (r,)).fetchone()[0]
    assert ("Accounts / Queries" in [p for _, p in svc.containers()])
    dup = svc.duplicate(c)
    assert len(svc.items()) == 6
    svc.rename(r, "List2")
    assert svc.get(r).name == "List2"
    svc.delete(c)
    assert [i.id for i in svc.items() if i.id in (c, f, r)] == []
    assert len(svc.items()) == 3 and svc.get(dup) is not None


def test_collection_validation(db):
    svc = CollectionService(db)
    with pytest.raises(CollectionError):
        svc.create_collection("   ")
    r_parent = svc.create_collection("A")
    r = svc.save_request("r", r_parent, RequestSpec())
    with pytest.raises(CollectionError):
        svc.create_folder("x", r)  # a request cannot hold children
    with pytest.raises(CollectionError):
        svc.save_request("y", 9999, RequestSpec())


# -- environments ----------------------------------------------------------------
def test_environment_secrets_live_only_in_store(db):
    store = MemoryCredentialStore()
    svc = EnvironmentService(db, store)
    e = svc.create("Dev")
    svc.set_variables(e, [EnvVar("host", "h", False), EnvVar("key", SECRET, True)])
    rows = db.conn.execute("SELECT name, value, is_secret FROM env_vars ORDER BY name").fetchall()
    assert [(r["name"], r["value"]) for r in rows] == [("host", "h"), ("key", "")]
    assert SECRET not in json.dumps([dict(r) for r in rows])
    assert {v.name: v.value for v in svc.get_variables(e)} == {"host": "h", "key": SECRET}
    svc.set_active(e)
    assert svc.active_variables() == {"host": "h", "key": SECRET}
    # removing the secret variable removes it from the keychain too
    svc.set_variables(e, [EnvVar("host", "h", False)])
    assert svc.get_variables(e)[0].name == "host" and len(svc.get_variables(e)) == 1
    svc.set_variables(e, [EnvVar("key", SECRET, True)])
    svc.delete(e)
    assert svc.active_id() is None
    assert store.get(0, f"env:{e}:key") is None


def test_environment_validation(db):
    svc = EnvironmentService(db, MemoryCredentialStore())
    e = svc.create("Dev")
    with pytest.raises(EnvironmentValidationError):
        svc.create("dev")  # names are unique, case-insensitive
    for bad in ([EnvVar("access_token", "x", False)], [EnvVar("bad name", "x", False)],
                [EnvVar("a", "1", False), EnvVar("a", "2", False)]):
        with pytest.raises(EnvironmentValidationError):
            svc.set_variables(e, bad)


# -- history ---------------------------------------------------------------------
def test_history_scrubbed_searchable_and_capped(db):
    h = HistoryService(db, max_entries=5)
    h.add(_spec(), "Prod", status=200, elapsed_ms=12.0, size=10)
    entry = h.list()[0]
    assert SECRET not in entry.url and entry.status == 200
    assert SECRET not in db.conn.execute("SELECT spec FROM history").fetchone()[0]
    for i in range(10):
        h.add(RequestSpec(url=f"https://a/{i}"), error="Cancelled." if i == 9 else "")
    assert len(h.list()) == 5
    assert [e.url for e in h.list("a/9")] == ["https://a/9"]
    assert h.load_spec(h.list()[0].id).url == "https://a/9"
    h.clear()
    assert h.list() == []


# -- UI wiring -------------------------------------------------------------------
def test_panels_smoke(qapp, db):
    store = MemoryCredentialStore()
    cs, es, hs = CollectionService(db), EnvironmentService(db, store), HistoryService(db)
    cp, ep, hp = CollectionsPanel(cs), EnvironmentsPanel(es), HistoryPanel(hs)
    cs.save_request("R", cs.create_collection("C"), RequestSpec(url="https://a"))
    assert cp.tree.topLevelItemCount() == 1 and cp.tree.topLevelItem(0).childCount() == 1
    es.create("Dev")
    assert ep.list.count() == 1
    hs.add(RequestSpec(url="https://a/b"), status=404)
    assert hp.list.count() == 1


def test_main_window_save_open_and_env_precedence(qapp, tmp_path):
    store = MemoryCredentialStore()
    w = MainWindow(db=Database(tmp_path / "w.db"), credentials=store)
    env = w.environments.create("Dev")
    w.environments.set_variables(env, [EnvVar("host", "h", False)])
    w.topbar.env_combo.setCurrentIndex(1)
    w.topbar.env_combo.activated.emit(1)  # what a user click emits
    assert w.environments.active_id() == env
    assert w.requests.variables()[0]["host"] == "h"

    tab = w.workspace.current_request() or w.workspace.new_request_tab()
    tab.load_spec(RequestSpec(method="GET", url="https://a/{{host}}"))
    c = w.collections.create_collection("C")
    item = w.collections.save_request("Req", c, tab.spec())
    tab.bind(item, "Req")
    tab.load_spec(RequestSpec(method="GET", url="https://changed"), "Req", item)
    w.save_current()  # bound + exists -> updates without a dialog
    assert w.collections.load_spec(item).url == "https://changed"
    w._open_saved(item)
    assert w.workspace.tab_for_item(item) is not None
    w.close()
