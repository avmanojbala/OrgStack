"""One-time migration from the pre-rename "Salesforce API Workbench" data.

* Copies the old SQLite file to the new location if the new one does not exist.
* Copies stored secrets from the old keychain service to the new one (never
  overwriting an existing new entry). Old entries are left in place so the
  user can roll back; nothing is deleted and nothing is logged but counts.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from pathlib import Path

from app.config import LEGACY_APP_DIR, LEGACY_ORG_DIR, LEGACY_KEYRING_SERVICE
from security.credential_store import ALL_KINDS, CredentialStore, KeyringCredentialStore

log = logging.getLogger(__name__)


def legacy_db_path(new_db_path: Path) -> Path:
    # AppDataLocation is <base>/<organization>/<application> on every OS.
    return new_db_path.parent.parent.parent / LEGACY_ORG_DIR / LEGACY_APP_DIR / "workbench.sqlite3"


def migrate_database(new_db_path: Path, old_db_path: Path | None = None) -> bool:
    old = old_db_path or legacy_db_path(new_db_path)
    if new_db_path.exists() or not old.is_file():
        return False
    new_db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(old, new_db_path)
    log.info("Migrated existing database to the OrgStack data folder")
    return True


def migrate_credentials(db_path: Path, new_store: CredentialStore, old_store: CredentialStore | None = None) -> int:
    old_store = old_store or KeyringCredentialStore(LEGACY_KEYRING_SERVICE)
    try:
        with sqlite3.connect(db_path) as con:
            org_ids = [r[0] for r in con.execute("SELECT id FROM orgs")]
    except sqlite3.Error:
        return 0
    copied = 0
    for org_id in org_ids:
        for kind in ALL_KINDS:
            try:
                if new_store.get(org_id, kind) is not None:
                    continue
                value = old_store.get(org_id, kind)
                if value is not None:
                    new_store.set(org_id, kind, value)
                    copied += 1
            except Exception:  # keychain unavailable/locked: skip, user can re-enter
                log.warning("Could not migrate a stored credential; re-enter it if needed")
    if copied:
        log.info("Migrated %d stored credential(s) to the OrgStack keychain service", copied)
    return copied
