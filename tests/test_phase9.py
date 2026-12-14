"""Phase 9 tests: packaging inputs are present and the app resolves bundled assets when frozen."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_spec_bundles_styles_and_keyring_backends():
    spec = (ROOT / "orgstack.spec").read_text()
    assert '("app/styles", "app/styles")' in spec
    assert "keyring.backends.macOS" in spec and "console=False" in spec
    assert (ROOT / "app/styles/theme.qss").exists() and (ROOT / "build.sh").exists()


def test_base_dir_uses_meipass_when_frozen(monkeypatch, tmp_path):
    import app.config as config
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    try:
        importlib.reload(config)
        assert config.BASE_DIR == tmp_path and config.THEME_FILE == tmp_path / "app/styles/theme.qss"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
    assert config.BASE_DIR == ROOT


def test_no_secrets_in_spec_or_build_script():
    text = (ROOT / "orgstack.spec").read_text() + (ROOT / "build.sh").read_text()
    for needle in ("client_secret", "password", "access_token"):
        assert needle not in text.lower()
