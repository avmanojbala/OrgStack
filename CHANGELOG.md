# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/); versions follow [SemVer](https://semver.org/).

## [Unreleased]

### Added
- **Chat** (sidebar section): ask questions about a connected org in plain language. Uses your own Anthropic API key (stored only in the OS keychain). The model can only *request* read-only tools (SOQL, Tooling query, describe, list objects, org limits, GET under `/services/data/`); OrgStack validates and runs them with the org's session. Org access tokens are never sent to the model, `{{…}}` template markers are rejected, results are capped and redacted, and history stays in memory. **Chat sends your messages and the org data the tools read to Anthropic's API.** No write actions. Verified with mocked model and org responses only, not a live model or org.
- Left-rail navigation with small captions, tabbed workspace, single top bar with a command palette (`Ctrl/Cmd+K`; `>` `@` `/` `#` `?` prefixes), and a bottom bar for org, environment and API version.
- Settings: colour mode (Dark / Light / System), six colour themes, a custom theme editor with contrast protection and shareable theme codes, and font family/size.
- Collections: single-click to open saved requests; hover **+** (add request) and trash (delete) buttons on collections and folders.
- Connections: new **Session ID (paste)** auth type. Paste a session ID / access token for an org URL; it is validated with a trivial query, kept in memory only (never SQLite or the keychain, never shown again) and discarded on disconnect, expiry, a 401, or when OrgStack quits. Disconnect does not revoke the pasted session. Verified against mocked responses only, not a live org.
- Metadata API tool: edit retrieved XML (with Save, unsaved-change prompts and a well-formedness check) and deploy it back through the Metadata API using the connected org's session. Validate-only is the default, a confirmation names the target org, deploys roll back on error, and the base64 package is kept out of the console. Verified against mocked responses only, not a live org.
- Metadata API tool: describes metadata types, lists components and retrieves them as XML using the connected org's own session (SOAP Metadata API, TLS verified). No CLI required; downloads are unpacked with zip-slip and size guards into `~/Documents/OrgStack/Metadata/`.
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
