# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/); versions follow [SemVer](https://semver.org/).

## [Unreleased]

### Added
- Left-rail navigation with small captions, tabbed workspace, single top bar with a command palette (`Ctrl/Cmd+K`; `>` `@` `/` `#` `?` prefixes), and a bottom bar for org, environment and API version.
- Settings: colour mode (Dark / Light / System), six colour themes, a custom theme editor with contrast protection and shareable theme codes, and font family/size.
- Collections: single-click to open saved requests; hover **+** (add request) and trash (delete) buttons on collections and folders.
- SOQL Query Builder: collapsible panel above the editor with a searchable object list ("N objects"), multi-select fields, filter chips (operators incl. LIKE / IN / IS NULL, AND/OR), Sort by, direction, nulls first/last and Max Records. Generates the SOQL into the editor; values are escaped and identifiers validated.
- Console panel at the bottom of the window: collapsible log of every request and response (headers and payload/body), newest first, with Copy and Clear. Session-only; secrets are masked.

### Changed
- Project renamed from *Salesforce API Workbench* to **OrgStack**; existing data and keychain secrets migrate automatically on first launch.

## [0.1.0] - Initial public release (date to be set at release)

### Added
- Desktop UI (PySide6) with dark theme, multi-org connection manager, collections, environments and history.
- OAuth: Authorization Code + PKCE, JWT Bearer, Client Credentials, Username-Password (legacy); secrets in the OS keychain, access tokens in memory only.
- Request builder with `{{variables}}`, Salesforce Org Session auth, response viewer (pretty/raw/preview/headers/cookies).
- SOQL editor, REST API explorer, Apex REST explorer, Composite/Batch/Tree, Bulk API 2.0, Tooling API, Anonymous Apex, Platform Events (CometD), Postman v2.1 import/export.
- API-version picker, org comparison, org limits and API-usage indicator, metadata explorer, async job monitor, Apex & Flow viewer.
- Install/launch/build scripts for macOS, Windows and Linux; PyInstaller spec; GitHub Actions for tests and packaging.

### Known limitations
- Verified with mocked transports only; not yet validated against a live org.
- Builds are unsigned; Windows and Linux builds are untested.
