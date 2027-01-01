<p align="center"><img src="assets/logo.svg" alt="OrgStack" width="820" height="600"></p>

# OrgStack

**A collection of tools for Salesforce engineering.** OrgStack is a local-first, Postman-style desktop client for Salesforce developers and integration engineers. Connect to one or more orgs, authenticate with OAuth, and run REST, SOQL, Apex REST, Composite, Bulk and Tooling API calls from a single app. Your data and credentials stay on your machine.

> **Status: early release (v0.1.0).** All features were verified with unit/UI tests against mocked Salesforce responses. They have **not** yet been validated against a live org by the maintainers; please report problems.

## Screenshots

Rendered from the running app (no org connected, so panels are empty). Live-data screenshots will be added once the app is validated against a real org.

| Dark (default) | Light |
|---|---|
| ![Collections, dark theme](docs/screenshots/collections-dark.png) | ![Collections, light theme](docs/screenshots/collections-light.png) |

| Tools panel (light) | Custom theme editor |
|---|---|
| ![Tools panel](docs/screenshots/tools-light.png) | ![Custom theme editor](docs/screenshots/custom-theme-editor.png) |

Hovering a collection or folder shows quick **+** (add request) and trash (delete) buttons:

![Collection hover actions](docs/screenshots/collection-hover-actions.png)

## Features

**Implemented** (tested with mocked transports):

- **Orgs & auth** – multiple orgs; OAuth *Authorization Code + PKCE*, *JWT Bearer*, *Client Credentials*, and legacy *Username-Password*. Secrets live in the OS keychain.
- **Request builder** – any HTTP method, params, headers, bodies (JSON/raw/XML/form/multipart), `{{variables}}`, environments, "Salesforce Org Session" auth.
- **Response viewer** – pretty/raw/preview, search, copy/save, masked sensitive headers and cookies.
- **Collections, environments, history**, and Postman v2.1 import/export. Single-click opens a saved request; hover a collection or folder for **+** (add a request) and a trash button (delete, with confirmation).
- **Console** (bottom of the window, `Ctrl/Cmd+\``) – collapsible log of every request and response with headers and payload/body, newest first; **Copy** and **Clear**. Held in memory for the session only; authorization headers, cookies and tokens are masked.
- **Command palette / search bar** (top of the window, `Ctrl/Cmd+K`) – type to search; `>` commands, `@` orgs, `/` saved requests, `#` history, `?` help.
- **Appearance** (Settings) – *Colour mode* **Dark / Light / System** (System follows your OS and switches live); six colour themes; a **Custom** theme editor (background, top bars, accent, buttons, text) with automatic contrast protection, shareable theme codes, and font family/size.
- **SOQL editor** with a collapsible **Query Builder** (searchable object picker, multi-select fields, filters, sort/direction/nulls, max records; incl. Tooling API, `queryAll`, CSV export), **REST API explorer**, **Apex REST explorer**.
- **Composite / Batch / Tree / Collections**, **Bulk API 2.0** (ingest + query), **Tooling API**, **Anonymous Apex**, **Platform Events** (CometD subscribe + publish).
- **Metadata API** – uses the org you connected in OrgStack (its own OAuth session, no Salesforce CLI needed). Load the org's metadata types, list components, and retrieve them as XML over the SOAP Metadata API. Files land in `~/Documents/OrgStack/Metadata/<org>/<Type>-<timestamp>`; XML is listed first in an editor: change a file and **Save** (XML is checked for well-formedness first), then **Deploy…** the folder back to the selected org. Deploys are **validate-only by default**, always ask for confirmation naming the org (production is called out), roll back on error, and show component and test failures. You can also **Copy XML** and **Save as…**. The org must be connected with the `api` scope; the session token stays in memory, is never shown, and is redacted from the console.
- **Chat** – a read-only assistant for the connected org. Bring your own Anthropic API key (saved in the OS keychain, never in SQLite). The model can only request read-only tools (SOQL, Tooling query, describe, list objects, limits, GET under `/services/data/`); OrgStack runs them with the org's session, so the org access token is never sent to the model. Results are capped and redacted. **Your messages and the org data the tools read are sent to Anthropic's API** – use a sandbox for sensitive orgs. Nothing is written to the org.
- **Debugging toolkit** – org limits, API-usage indicator, object/field metadata explorer, async job monitor, Apex & Flow source viewer, API-version picker, two-org comparison.

**Partially implemented / known gaps:**

- Platform Events use CometD only (no gRPC Pub/Sub API).
- Flow definitions are shown as JSON, not a diagram. Async monitor covers Apex jobs and Bulk ingest jobs only.
- Anonymous Apex does not return debug logs. No SOQL autocomplete.
- Details and limits: [`docs/feature-notes.md`](docs/feature-notes.md).

**Planned** (see [Roadmap](#roadmap)): signed/notarized builds, auto-update, live-org validation, live-data screenshots, SOQL autocomplete.

## Technology stack

Python 3.12+ · [PySide6](https://doc.qt.io/qtforpython-6/) (Qt 6) · [HTTPX](https://www.python-httpx.org/) · SQLite · [keyring](https://pypi.org/project/keyring/) · [PyJWT](https://pyjwt.readthedocs.io/) · pytest · PyInstaller.

## Prerequisites

- **Python 3.12 or newer** (3.13 is tested). Not needed if you use a packaged build once releases exist.
- ~1 GB free disk space (PySide6 is large) and internet access for the install.
- A Salesforce org and a **Connected App / External Client App** (see [Salesforce authentication setup](#salesforce-authentication-setup)).
- **Linux only:** Qt runtime libraries and a Secret Service keyring (see below).

## Installation

Clone first (all platforms):

```bash
git clone https://github.com/avmanojbala/orgstack.git
cd orgstack
```

The install scripts create a private `venv/` inside the project and never change global Python packages, your database or stored credentials. Re-running them is safe.

### macOS

Install Python 3.12+ if needed (`brew install python@3.12` or from [python.org](https://www.python.org/downloads/)), then:

```bash
./scripts/install.sh
./scripts/run.sh
```

### Windows

Install Python 3.12+ from [python.org](https://www.python.org/downloads/) (tick *Add python.exe to PATH*), then in Command Prompt or PowerShell:

```bat
scripts\install.bat
scripts\run.bat
```

### Linux

Debian/Ubuntu example (other distros: install the equivalents):

```bash
sudo apt install python3 python3-venv python3-pip \
  libxcb-cursor0 libxkbcommon0 libgl1 libegl1 libfontconfig1 \
  gnome-keyring libsecret-1-0
./scripts/install.sh
./scripts/run.sh
```

Saving credentials needs a running Secret Service (GNOME Keyring or KWallet). On a headless/minimal desktop without one, credentials cannot be stored.

### Manual install (any OS)

```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
python -m pip install -r requirements.txt
python main.py
```

### Standalone builds

Packaged downloads (no Python needed) are **planned for GitHub Releases** (`OrgStack-macOS.zip`, `-Windows.zip`, `-Linux.tar.gz`). Until a release is published, you can build one for your own OS: `./scripts/build.sh` (macOS/Linux) or `scripts\build.bat` (Windows). Builds are per-OS; PyInstaller does not cross-compile. Status: the macOS build launched in a headless smoke test on the maintainer's Mac; Windows and Linux builds are **untested**. Builds are **unsigned**: on macOS right-click → *Open* the first time (or run `xattr -dr com.apple.quarantine "OrgStack.app"`); Windows SmartScreen will warn ("More info → Run anyway").

## Salesforce authentication setup

1. In Salesforce: **Setup → App Manager → New Connected App** (or an External Client App) and enable **OAuth Settings**.
2. Choose the flow you want:

| Flow | Connected App settings | Notes |
|---|---|---|
| Authorization Code + PKCE (recommended) | Callback URL `http://localhost:8080/callback` (any free port); scopes `api`, `refresh_token` | Opens your browser. Client secret optional if the app doesn't require it. |
| JWT Bearer | "Use digital signatures" + upload a certificate; pre-authorize the user | Paste the matching **private key** into the app. |
| Session ID (paste) | None; use your org's own URL (My Domain) as the org URL | Paste a session ID / access token (e.g. from `sf org display --verbose`) when you click Connect. Kept in memory only, never saved, and discarded on disconnect, expiry or quit. Some UI-only sessions can't call the API. |
| Client Credentials | Enable the flow and set a "Run As" user; use your **My Domain** login URL | Needs the consumer secret. |
| Username-Password (legacy) | Flow enabled in org | Discouraged; may be disabled in your org. |

3. Copy the **Consumer Key** (and **Consumer Secret** if used).

Secrets you enter in the app are stored only in your OS keychain (macOS Keychain / Windows Credential Manager / Secret Service), never in SQLite or files.

## Using the app

### Launch

```bash
./scripts/run.sh        # macOS / Linux
scripts\run.bat         # Windows
```

### Create your first connection

1. Left rail → **Orgs** → **Add**. Enter a name, pick the environment (Production, Sandbox, Developer Edition or Custom Domain), the **login URL**, the **auth flow**, the **Consumer Key**, and for Authorization Code the **Callback URL** and scopes.
2. Select the org → **Credentials…** → enter the secret / private key / password → save.
3. Click **Connect**. For Authorization Code your browser opens; approve access. The org shows as connected.
4. Optional: pick the **API version** in the bar at the bottom of the window (default `v62.0`; the list comes from your org). The same bar holds the org and environment pickers.

### Your first API request

1. Open a request tab. Set **Method** `GET`, **Authorization** → *Salesforce Org Session*.
2. Enter the URL using the built-in variables, which resolve to your org's real instance URL and API version:

```
{{instance_url}}/services/data/{{api_version}}/sobjects/Account
```

   For example `https://yourdomain.my.salesforce.com/services/data/v62.0/sobjects/Account`.
3. Click **Send**. Status, time and size show above the response; use **Pretty / Raw / Preview**, **Headers** and **Cookies**. The token is attached only over https to your org's own host.

### SOQL

Left rail → **Tools** → **SOQL Editor** → `SELECT Id, Name FROM Account LIMIT 10` → **Run** (Ctrl/Cmd+Enter). Use *Tooling API* for Tooling objects, **Load More** for further pages, **Export CSV…** to save.

### Apex REST endpoints

Left rail → **Tools** → **Apex REST Explorer**. Enter the path of your `@RestResource`, e.g. `MyService/v1/items?limit=5` (becomes `/services/apexrest/MyService/v1/items`), choose the method, add a JSON body if needed, **Send**. There is no class discovery; enter paths manually.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Python 3.12+ not found` | Install Python 3.12+ and re-run the install script. |
| Windows: `python` not recognized | Re-install Python with *Add to PATH*, or use the `py` launcher. |
| Linux: `Could not load the Qt platform plugin "xcb"` | `sudo apt install libxcb-cursor0 libxkbcommon0 libgl1 libegl1` |
| Linux/other: "No recommended backend" / cannot save credentials | Start GNOME Keyring or KWallet (`sudo apt install gnome-keyring libsecret-1-0`), then log in again. |
| Browser login never returns | Callback URL in the app must exactly match the Connected App's (`http://localhost:<port>/<path>`), and the port must be free. |
| `invalid_client_id` / `invalid_grant` | Check consumer key/secret, the login URL for your org type, and that the Connected App is approved for the user. New Connected Apps can take a few minutes to activate. |
| "Not authenticated" after restart | Expected; access tokens are memory-only. Click **Connect** (a stored refresh token reconnects silently). |
| macOS: app "can't be opened" | Right-click → Open, or `xattr -dr com.apple.quarantine <app>`. |
| Tests/CI: no display | Set `QT_QPA_PLATFORM=offscreen`. |

Database location can be overridden with the `ORGSTACK_DB_PATH` environment variable (the older `SFWB_DB_PATH` still works).

## FAQ

**Does it send my data anywhere other than Salesforce?** No. There is no telemetry or backend; requests go only to the hosts you configure.

**Where are credentials and data stored?** Secrets: OS keychain. Orgs, collections, history: a SQLite file in your per-user app-data folder (no secrets, no tokens, no response bodies).

**Can I use it with sandboxes / custom domains?** Yes; choose the environment or a Custom Domain and enter the login URL.

**Why is Windows/macOS warning about the app?** Builds are not code-signed yet.

**Is it affiliated with Salesforce?** No. Salesforce is a trademark of Salesforce, Inc.

## Development

```bash
python3 -m venv venv && source venv/bin/activate
python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest tests        # Windows PowerShell: $env:QT_QPA_PLATFORM="offscreen"
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Security reports: [SECURITY.md](SECURITY.md). History: [CHANGELOG.md](CHANGELOG.md).

## Upgrading from "Salesforce API Workbench"

OrgStack was previously named *Salesforce API Workbench*. On first launch it copies your old database and keychain entries to the new names (the old ones are left untouched, so you can roll back).

## Roadmap

- Validate every flow and tool against live orgs and fix what is found.
- Add screenshots with live org data.
- Code-signed/notarized macOS and signed Windows builds; tested Linux build; published GitHub Releases.
- SOQL autocomplete and column sorting; richer Flow viewing; gRPC Pub/Sub API.
- Optional auto-update check.

## License

MIT — see [LICENSE](LICENSE). Replace the copyright holder placeholder before publishing.
