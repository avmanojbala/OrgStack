# Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private reporting: the repository's **Security → Report a vulnerability** tab (enable *Private vulnerability reporting* in repository settings). Include the affected version, OS, reproduction steps and impact. We aim to acknowledge reports within a few days.

## What not to share publicly

Never post access/refresh tokens, consumer secrets, private keys, passwords, session IDs, `Authorization` headers, org IDs/usernames you consider sensitive, real record data, or screenshots/logs containing them — in issues, PRs or discussions. Redact before sharing. If you pasted a secret by accident, **revoke/rotate it immediately** (Salesforce Setup → Connected Apps / Session Management).

## Credential handling in the app

- Secrets (consumer secret, private key, password, refresh token) are stored only in the OS credential store via `keyring`.
- Access tokens are held in memory only and are never shown in the UI.
- Tokens and secrets are redacted from logs, history and saved requests; TLS verification is never disabled.
- No telemetry; the app talks only to the Salesforce hosts you configure.

## Expectations for contributors

Never commit credentials, `.env` files, databases, keys or certificates. Follow the security rules in [CONTRIBUTING.md](CONTRIBUTING.md).

## Supported versions

Only the latest release receives security fixes.
