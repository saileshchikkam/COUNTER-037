# COUNTER-037

![COUNTER-037 Receipt logo](docs/images/counter-mark.png)

**GST Billing Studio for Windows and Android**

Every bill. Every detail.

COUNTER-037 is a local-first workspace for creating invoices, finding past bills, and exporting sales records. The Soft Precision interface keeps the editor, A4 preview, and billing actions on one screen. The existing public release is **1.0.0-rc4** for Windows x64. The shared Windows and Android **0.6.0-dev** source is a development candidate. Use synthetic records.

## Key features

- Create and reopen drafts, reuse customers and products, and look up issued bills in Invoice Book.
- Preview, export, and print the original invoice. The candidate supports GST-inclusive 5% and 18% calculation and selects the applicable domestic tax split.
- Export Excel sales reports and use Data Vault to verify backups and recover records. PDF and Excel files are grouped by year and month, with date folders for individual invoices and daily reports.

## Screenshots

Both views use synthetic records.

![Billing Studio in light mode](docs/images/billing-studio-light.png)

![Billing Studio in dark mode](docs/images/billing-studio-dark.png)

## Shared application family

Windows supports local billing after business setup without an Android companion. Android supports standalone setup or authenticated Desktop Link, with explicit single-writer authority handover where supported. The two platforms share financial specifications, GST parity fixtures, Soft Precision design and signed synchronization. Editions use isolated configuration, data, cryptographic identities, package identifiers and update channels. A previously used standalone phone cannot automatically combine independent financial history with a desktop ledger. Production issuance remains approval-gated.

See [edition architecture and build guide](docs/edition-architecture.md).

## Install on Windows

1. Open [GitHub Releases](https://github.com/saileshchikkam/COUNTER-037/releases) and select Windows RC4 when available.
2. Compare the installer SHA-256 with the published checksum. The candidate is unsigned. Keep Windows trust protections enabled.
3. Run Setup on Windows 10 22H2 or Windows 11 x64. Select **Fresh installation**, **Reconnect existing business data**, or **Restore from backup**. Choose an application folder and a separate data folder.
4. Open **COUNTER-037** from the Start menu. See the [installation and recovery guide](docs/windows-rc4-correction.md).

## Local files and security

The bundled backend listens on loopback and requires a per-launch session token. Development and the installed candidate use separate local stores. Uninstall retains the data folder and its backups. Use Data Vault to keep a verified copy on a separate device.

A Windows user with access to the data folder can read its contents. Use Windows account permissions and drive encryption to protect it. Production issuance requires separate approval. See the [release limitations](docs/audits/V1.0-RELEASE-BLOCKERS.md) and [third-party notices](docs/windows-third-party-notices.md).

## Technology

React, TypeScript, Vite and Material Web provide the interface. Python, SQLite, PySide6 and Qt WebEngine provide the desktop runtime. Qt renders PDFs, XlsxWriter creates reports, PyInstaller bundles the app, and Inno Setup installs it. See the [engineering notes](docs/engineering.md) for development setup.

Windows requires the current [Microsoft Visual C++ v14 Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). It is installed separately from Microsoft. Setup checks for the Windows runtime before installing.
