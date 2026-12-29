# COUNTER-037 — Every bill. Every detail.

![COUNTER-037 Receipt logo](docs/images/counter-mark.png)

**GST Billing Studio for Windows and Android**

Complex engineering. Simple billing.

COUNTER-037 is a local-first GST billing workspace for creating invoices, reusing customer and product libraries, preserving immutable original PDF documents, exporting Excel sales reports, and optionally synchronizing between Windows and Android over an authenticated local connection.

## Release status

The current stable public software release is **[v1.0.0](https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0)** (`COUNTER-037-Setup-1.0.0-x64.exe` and `COUNTER-037-1.0.0.apk`). See [V1.0.0 release notes](docs/COUNTER-037-V1.0.0-RELEASE-NOTES.md), [release status and known limitations](docs/RELEASE-STATUS.md), and the [Phase 09 acceptance matrix](docs/audits/COUNTER-MOBILE-PHASE09.md).

Genuine production tax invoice issuance remains business-specific and requires owner and accountant approval before configuring an authorized production policy (`PRODUCTION-CHECKLIST.md`). Out of the box, the application operates cleanly in practice/evaluation mode with explicit practice markings.

## Features and supported platforms

- **Platforms**: Windows 10 22H2 or Windows 11 (`x64`, requires Microsoft Visual C++ v14 x64 Redistributable) and Android 14+ (`API 34+`, `ARM64` & `x86_64`).
- **Offline-first billing**: Billing Studio with live A4 preview, inclusive Selling Price calculation (`5%` and `18%` GST rules, CGST+SGST / IGST place-of-supply handling), draft revision guards, customer/product libraries, Invoice Book, and Business Reports.
- **Immutable PDF archival & exports**: Checksum-verified original PDFs stored inside the protected local store, customer-first readable copies (`Customer Name-Invoice Number-DD-MM-YYYY.pdf`, toggleable for privacy), Windows Save As / Android SAF folder picker, and typed XlsxWriter sales reports.
- **Desktop Link (`protocolVersion: 2`)**: Pinned TLS 1.3 + ECDSA-signed local synchronization over LAN Wi-Fi or Android hotspot (no internet required), preserving one shared sequential financial-year invoice series (`001`, `002`, ...) with single-holder authority handover and `peer-rollback` detection.

## Screenshots

Windows views use synthetic records. The Android view shows the clean first-run application on a physical handset.

![Billing Studio in light mode](docs/images/billing-studio-light.png)

![Billing Studio in dark mode](docs/images/billing-studio-dark.png)

![Android Home — clean first run](docs/images/android-home-rc9.png)

## Install and start billing

1. Download the `1.0.0` Windows installer (`COUNTER-037-Setup-1.0.0-x64.exe`), Android APK (`COUNTER-037-1.0.0.apk`), and `SHA256SUMS-1.0.0.txt` from [GitHub Releases (`v1.0.0`)](https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0).
2. Verify each download's **SHA-256** checksum against `SHA256SUMS-1.0.0.txt`. Note that the Windows installer is currently unsigned (`NotSigned` Authenticode); keep Windows Defender enabled and install manually via the verified checksum.
3. On Windows, run Setup and choose Fresh installation, Reconnect existing data folder, or Restore from a verified backup. Keep application binaries and business data folders separate.
4. Configure your Business Profile in **Settings → Business Profile** and create your first invoice in **Billing Studio**.
5. On Android (`v11`, signed with `public.p12`), choose **Use standalone on this phone** for independent mobile billing, or open **Settings → Desktop Link** on Windows and scan/pair with your Android app over Wi-Fi or hotspot.

See [Windows installation and recovery](docs/windows-rc4-correction.md) and [edition architecture](docs/edition-architecture.md).

## Offline operation & safety boundaries

The linked product uses **one shared consecutive invoice series**. Only the device currently holding verified active authority may finalize an invoice while disconnected; transfer authority over authenticated Desktop Link before switching primary billing devices. The non-holder can save drafts offline at any time. A standalone phone with existing issued history requires explicit reconciliation before pairing.

- Full offline disk/device-image snapshot rollback resistance after authority handover cannot be physically guaranteed without dedicated monotonic hardware counters; never restore an older active authority snapshot.
- Do not activate genuine tax billing without completing [GST qualification checklist](docs/PRODUCTION-CHECKLIST.md) with your tax advisor/accountant.

## Documents and recovery

Original PDFs stay inside the protected application archive alongside the SQLite store. Exported readable copies (`Download PDF`, `Save As`, Android `Documents` hierarchy) and Excel reports (`Sales Excel Sheets`, `Excel Reports`) are separate copies from immutable originals.

Use **Data Vault** on Windows for linked backups, and passphrase-encrypted portable recovery exports on standalone Android (inspection-only; never reactivates stale issuance authority). Keep independent backups outside the same internal drive. See [backup and recovery guide](docs/BACKUP-RECOVERY.md), [privacy](PRIVACY.md), and [security reporting](SECURITY.md).

## Development

React, TypeScript, Vite, and Material Web power the Windows UI; Python, SQLite, PySide6, Qt WebEngine, and XlsxWriter power the desktop runtime; React Native and Kotlin power Android (`minSdk 34`, `compileSdk/targetSdk 37`). PyInstaller and Inno Setup bundle Windows.

Platform source: [Windows desktop UI](web), [Windows runtime](counter), [Android application](mobile/phase01a/app), and [shared verification](tests).

See [engineering notes](docs/engineering.md), [changelog](CHANGELOG.md), and [production configuration boundary](docs/PRODUCTION-CONFIGURATION.md). Windows requires the [Microsoft Visual C++ v14 Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). The public source is licensed under the [MIT License](LICENSE); third-party components retain their own licenses ([notices](docs/windows-third-party-notices.md)).

## Architecture

```mermaid
flowchart LR
  W[Windows Billing Studio] --> WL[Local SQLite ledger and original PDF archive]
  A[Android Billing Studio] --> AL[Local protected ledger and original PDF archive]
  WL <-->|Authenticated Desktop Link v2| AL
  WL --> E[Excel reports and Data Vault backups]
  AL --> S[PDF export and encrypted recovery copies]
```

## Author

[Sailesh Chikkam](https://github.com/saileshchikkam) — COUNTER-037.
