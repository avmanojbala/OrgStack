# Contributing

Thanks for helping improve OrgStack!

## Fork and branch

1. Fork the repository on GitHub, then clone your fork:
   ```bash
   git clone https://github.com/<you>/orgstack.git
   cd orgstack
   git remote add upstream https://github.com/YOUR_GITHUB_USERNAME/orgstack.git
   ```
2. Create a feature branch from `main`: `git checkout -b feature/short-description`.

## Development environment

```bash
python3 -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
python -m pip install -r requirements-dev.txt
python main.py
```

## Tests

```bash
QT_QPA_PLATFORM=offscreen python -m pytest tests     # Windows PowerShell: $env:QT_QPA_PLATFORM="offscreen"
```

Tests use mocked HTTP transports and an in-memory credential store; they must never need a real org, network or keychain. Add tests for every behaviour change.

## Coding standards

- Python 3.12+, PEP 8, type hints, `from __future__ import annotations`.
- Keep UI (`ui/`) separate from logic (`services/`, `integrations/`, `database/`, `security/`). Widgets never do HTTP themselves; they hand a `RequestSpec` to the request controller.
- Handle exceptions and log through `logging`; never log tokens, secrets or full request/response bodies.
- **Security rules (non-negotiable):** no secrets in SQLite, files or history; use `keyring`; never disable TLS verification; never display access tokens; attach session tokens only over https to the org's own hosts; validate anything placed into URLs.

## Pull requests

1. Rebase on `upstream/main`, make sure tests pass.
2. Update `README.md`/`CHANGELOG.md` (under *Unreleased*) when behaviour changes.
3. Push your branch and open a PR describing what changed, why, and how you tested it (include OS and Python version). Keep PRs focused.
4. Never include real org data, tokens or screenshots showing them.
