# Feature and security notes

Detailed behaviour, safeguards and known limitations per feature. For installation and first use see the [README](../README.md).

## Authentication ()

- Secrets (consumer secret, private key, password, **refresh token**) live only in the OS keychain via `keyring`
  (service `orgstack`, key `org:<id>:<kind>`). SQLite holds no secrets.
- Access tokens are kept **in memory only**, never shown in the UI, and expire after 90 minutes; on restart every org
  shows "Not authenticated" (a stored refresh token is used to reconnect silently).
- Tokens, secrets and keys are redacted from log output and error messages. TLS verification is never disabled.
- PKCE uses the stdlib (no Authlib); JWT signing uses PyJWT. Callback URL must be `http://localhost:<port>/<path>`.
- Select an org (Connections) → **Credentials…** to store secrets → **Connect**.

## Sending requests 

- Built-in variables: `{{instance_url}}`, `{{api_version}}`, `{{access_token}}`, `{{login_url}}`, `{{org_name}}` (from the selected org). Undefined variables block the send with a clear message.
- Authorization → **Salesforce Org Session** attaches the selected org's token, but only over https to that org's own instance URL (otherwise the request is refused).
- Send runs on a worker thread; the button becomes **Cancel** while in flight. A 401 drops the session so the org shows "Not authenticated".
- Limits: 60 s timeout, 25 MB response cap, up to 5 redirects. Logs record only method, host/path and status.

## Response viewer 

- **Body**: Pretty (JSON/XML indented, syntax coloured), Raw, and Preview (HTML rendered offline, images shown as pictures).
- **Find**: type in "Find in body…" – all matches highlighted, Prev/Next to step, match count shown.
- **Copy / Save…**: Copy puts the displayed text on the clipboard; Save… writes the *exact* response bytes (suggested name from `Content-Disposition`).
- **Headers** tab: `Authorization`, `Proxy-Authorization`, `X-SFDC-Session` and `Set-Cookie` values are masked.
- **Cookies** tab: parsed from `Set-Cookie`; values are always masked.

Safeguards / limits: pretty-printing is skipped above 2 MB, colouring above 512 KB, and only the first 5 MB is displayed (Save… keeps the full body). HTML preview never loads external resources or follows links. Binary bodies show a notice instead of garbled text. Preview of XML/JSON/text falls back to Pretty.

## Collections, environments, history 

- **Collections** (sidebar → Collections): collection › folder › request tree. `Ctrl/Cmd+S` saves the
  current tab (updates it if already saved, otherwise asks where); `Ctrl+Shift+S` always asks.
  Double-click a request to open it; right-click for New Folder / Rename / Duplicate / Delete.
- **Environments** (sidebar → Environments, or the top-bar picker): named variable sets
  (Development, UAT, Production…). Use them as `{{name}}`. Built-ins (`instance_url`, `api_version`,
  `access_token`, `login_url`, `org_name`) always win and cannot be redefined.
- **History** (sidebar → History): last 500 requests with status/time; double-click reopens in a tab.

### Secret handling
- Variables marked **Secret** are stored in the OS keychain; SQLite keeps an empty value.
- Saved requests and history store the *unresolved* request (`{{var}}` kept) with literal secrets blanked:
  secret headers (Authorization, Cookie…), params/form fields named like `password`/`client_secret`/`token`,
  URL query secrets, JSON body keys with those names, and bearer tokens. Values that are only `{{var}}` refs are kept.
- No response bodies or resolved tokens are ever stored.

### Known limitations
- Secrets are only detected by name/shape. A secret typed into a non-JSON body (XML, text, form-encoded text)
  or a templated JSON body is stored as typed — put it in an environment secret variable and reference it.
- No drag-and-drop moving between folders (rename/duplicate/delete only).
- A tab's title is not refreshed if the saved request is renamed in the tree while open.

## SOQL Editor, REST Explorer, Apex REST Explorer 

Open them from the **SF Tools** sidebar section; each opens as a tab. They need an
org with an active session (connect it first). `Ctrl+Enter` runs the current tab.

- **SOQL Editor** – syntax-highlighted editor, optional *Tooling API* and *Include deleted*
  (`queryAll`). Results show in a table (relationship fields flattened to `Account.Name`,
  child subqueries as `[n records]`), a *Raw* tab shows the JSON. *Load More* follows
  `nextRecordsUrl`; *Export CSV…* saves the loaded rows; *Open as Request* sends the call to
  a normal request tab (where it can be saved to a collection).
- **REST API Explorer** – method + path against the org instance, with presets (Versions,
  Resources, Limits, Describe Global, Recent, userinfo, Tooling sobjects), a filterable
  sObject list (click = describe), params/headers/body.
- **Apex REST Explorer** – enter a path such as `MyService/v1/items?limit=5`; it is
  normalised to `/services/apexrest/...`. JSON bodies are validated before sending.

All calls use the org's session token, run off the UI thread, resolve `{{variables}}`, and
are recorded in History like any other request.

**Security**
- The session token is attached only over https to the org's own instance/login host;
  anything else is refused before sending.
- `nextRecordsUrl` is followed only if it matches `/services/data/vNN.N/[tooling/]query[All]/<id>`.
- CSV export prefixes cells beginning with `= + - @ tab CR` with `'` (formula-injection guard).
- The token is never displayed or logged.

**Limitations**
- No SOQL field/object autocomplete; no column sorting.
- Apex REST has no class discovery (enter paths manually).
- Rows are capped at 50,000 in the UI; further pages load via *Load More*.
- SOQL goes through `{{var}}` resolution, so a literal `{{` errors.
- Child subqueries appear as counts only.
- Ctrl+S saves request tabs only (use *Open as Request* to save a tool call).
- Tool tabs are not restored on restart.
- Not yet exercised against a live org; verified with mocked transports (104 tests).

## Composite, Bulk, Tooling, Platform Events, Postman 

Open any tool from the sidebar's **SF Tools** panel; all of them use the selected org's session.

| Tool | What it does |
|---|---|
| Composite / Batch / Tree | Composite, Batch, sObject Tree and sObject Collections (create/update). Up to 25 sub-requests; per-sub-request result table plus raw JSON. |
| Bulk API 2.0 | Ingest (insert/update/upsert/delete/hardDelete from CSV) and Query jobs. Polls every 2 s, can be cancelled (sends `Aborted`), saves successful/failed/unprocessed CSVs. |
| Tooling API | Same explorer as REST, rooted at `/tooling`, with Tooling presets and sObject describe. |
| Anonymous Apex | `executeAnonymous` via the Tooling API (confirmation on first run per tab). |
| Platform Events | CometD subscriber (`/event/Name__e`, `/data/XChangeEvent`; new or all-retained replay) and an event publisher. |
| Postman | File menu: import/export collections (v2.1) and environments. |

### Security notes
- Bulk CSV data is sent **verbatim**: it is never `{{variable}}`-expanded, and never stored in history/collections (the saved spec holds a placeholder).
- Ingest jobs always ask for confirmation; composite bodies containing DELETE sub-requests ask too.
- Job ids, locators, channels and sObject names are validated before being placed in URLs.
- The streaming token goes only to the org's https instance host; TLS verification stays on.
- Postman import treats the file as untrusted: 10 MB / 5000 items / depth 12 limits, all-or-nothing, scripts are never run, literal bearer tokens are dropped, unsupported auth becomes "No Auth" with a warning.
- Postman environment export never writes secret values.
- Query CSV exports neutralise spreadsheet-formula prefixes.

### Limitations
- Streaming uses CometD only (no gRPC Pub/Sub API); the log keeps the last 1000 events.
- Bulk query results are capped (200 pages / ~100 MB); the preview shows the first 1000 rows (the saved CSV has all downloaded rows).
- Anonymous Apex does not return debug logs and is limited to ~12k characters (GET).
- Postman scripts, unsupported auth types, file fields and GraphQL bodies are skipped.

## Packaging

```bash
./build.sh
```

Output: `dist/OrgStack.app` (macOS) or `dist/OrgStack/` (other platforms), built from `orgstack.spec` (one-folder, windowed, unused Qt modules excluded, `app/styles` bundled, keyring backends included).

- Build on each target OS; PyInstaller does not cross-compile.
- Nothing secret is bundled: no credentials, tokens or databases. User data lives in the per-user data directory and the OS keychain, as in development.
- The bundle is unsigned. On macOS, right-click → Open the first time, or sign/notarize with your Developer ID (`codesign`, `notarytool`) before distributing.
- Smoke test: `ORGSTACK_DB_PATH=/tmp/x.db "dist/OrgStack.app/Contents/MacOS/OrgStack"`.

## API versions, comparison and debugging toolkit 

All of these are **read-only** (GET / SOQL SELECT) and use the selected org's session; tokens are never shown or logged.

- **API version picker (status bar)** – lists the org's supported versions (`GET /services/data/`) and overrides `{{api_version}}` for this session. "Org default" restores the per-org setting.
- **Org Comparison** – runs the same SOQL query or REST GET path against two orgs (each with its own token, host and optional API version) and shows a summary, side-by-side JSON and a unified diff. Only the first query page is compared; rows match by `Id` when unique.
- **Org Limits** – `/limits` table sorted by % used (orange ≥ 80 %, red ≥ 95 %), filter box, optional 30 s auto-refresh. The status bar also shows daily API usage from the `Sforce-Limit-Info` header of any response.
- **Metadata Explorer** – searchable sObject list, fields (type, length, required, references, formula), child relationships, active picklist values, *Copy SELECT* and CSV export.
- **Async Jobs** – `AsyncApexJob` and Bulk API 2.0 ingest jobs, filter, optional 15 s polling; failed rows red, active rows amber.
- **Apex & Flow Viewer** – lists Apex classes/triggers/flows through the Tooling API and shows source (or Flow metadata JSON) read-only, with copy/save. Managed-package code is hidden by Salesforce.

Limitations: the limits/usage figures depend on what the org returns; Flow metadata is shown as JSON, not a diagram; Bulk monitoring covers ingest (not query) jobs.
