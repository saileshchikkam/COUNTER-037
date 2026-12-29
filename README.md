# COUNTER-037 — Every bill. Every detail.

![COUNTER-037 Receipt logo](docs/images/counter-mark.png)

**GST Billing Studio for Windows and Android**

Complex engineering. Simple billing.

COUNTER-037 is a local-first billing workspace for creating invoices, reusing customer and product information, preserving original PDF documents and reviewing sales. The Soft Precision interface brings billing, the invoice book and settings together across the two platforms.

## Release status

The published public Windows release is [1.0.0-rc4](https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0-rc4), a prerelease. The maintained source is 1.0.0-rc9 with Phase 08 branding, update and qualification improvements. Stable V1.0.0 and genuine production invoice issuance remain pending qualification. Use synthetic records during evaluation. See [release status and limitations](docs/RELEASE-STATUS.md).

## Features and supported platforms

- Windows 10 22H2 or Windows 11 x64, with the supported Microsoft Visual C++ v14 x64 runtime. Android 14 and later, ARM64 or x86_64 for the candidate builds.
- Saved drafts, product and customer libraries, invoice history and GST-inclusive calculations for the supported 5% and 18% ordinary domestic goods workflows.
- A4 invoice originals, export, PDF viewing and native print/share actions where the platform supports them.
- Excel sales reports, verified document archives and recovery copies.
- Standalone local billing or optional authenticated Desktop Link on compatible editions.

## Screenshots

Windows views use synthetic records. The Android view shows the actual clean first-run application on a physical handset.

![Billing Studio in light mode](docs/images/billing-studio-light.png)

![Billing Studio in dark mode](docs/images/billing-studio-dark.png)

![Android Home — clean first run](docs/images/android-home-rc9.png)

## Install and start billing

1. Download the applicable public artifact and checksum from [GitHub Releases](https://github.com/saileshchikkam/COUNTER-037/releases). The published RC4 installer is an unsigned candidate. Keep Windows protections enabled. No public Android stable artifact has been published. [Direct RC4 Windows download](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0-rc4/COUNTER-037-Setup-v1.0.0-rc4-x64.exe).
2. Compare the file SHA-256 with the published manifest. On Windows, run Setup and choose Fresh installation, Reconnect existing business data, or Restore from a verified backup. Keep application and data folders separate.
3. Open COUNTER-037, configure a business profile for the supported environment, and create a draft in Billing Studio. Review tax treatment, customer details, quantities and the preview before finalizing.
4. For standalone Android evaluation, choose standalone setup and configure the profile. For linked use, open Settings → Desktop Link on Windows and display its pairing QR. On Android, open Desktop Link and scan the correct edition's QR.
5. Keep prior installations and backups until migration and signing compatibility are confirmed. Never reinstall to resolve a numbering or trust conflict.

See [Windows installation and recovery](docs/windows-rc4-correction.md) and [edition architecture](docs/edition-architecture.md).

## Offline operation

The linked product uses one shared consecutive invoice series. Only the device with verified active issuance authority can finalize while the peer is unavailable. Transfer authority over an authenticated connection before working independently on the other device. The non-holder can save drafts while offline. A standalone phone with issued history or independently created catalog records requires explicit reconciliation before linking.

## Documents and recovery

Original PDFs stay in the verified application archive. Windows organizes readable copies and Excel reports by date and reporting period. Candidate Phase 07 source adds native Save As and an export-folder preference on Windows, and Android's system folder picker and structured default Downloads hierarchy. Exported copies are separate from immutable originals.

Use Windows Data Vault for linked recovery. Portable recovery inspection never reactivates a stale numbering ledger. Keep a verified copy on independent storage and preserve any later receipts before recovery. See [backup and recovery guide](docs/BACKUP-RECOVERY.md) for the shared safety model, [privacy](PRIVACY.md), and [security reporting](SECURITY.md).

## Development

React, TypeScript, Vite and Material Web provide the Windows UI. Python, SQLite, PySide6 and Qt WebEngine provide the local desktop runtime. Android uses React Native and native Kotlin financial, ledger, PDF and networking components. PyInstaller and Inno Setup bundle Windows.

Platform source: [Windows desktop UI](web), [Windows runtime](counter), [Android application](mobile/phase01a/app), and [shared verification](tests).

See [engineering notes](docs/engineering.md), [changelog](CHANGELOG.md) and [GST production qualification checklist](docs/PRODUCTION-CHECKLIST.md). Use the existing application paths and synthetic development stores.

Windows requires the [Microsoft Visual C++ v14 Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). The public source is licensed under the [MIT License](LICENSE). Third-party components retain their own licenses. See [notices](docs/windows-third-party-notices.md).


## Architecture

```mermaid
flowchart LR
  W[Windows Billing Studio] --> WL[Local SQLite ledger and original PDF archive]
  A[Android Billing Studio] --> AL[Local protected ledger and original PDF archive]
  WL <-->|Authenticated Desktop Link| AL
  WL --> E[Excel reports and recovery copies]
  AL --> S[PDF export and encrypted recovery copies]
```

Windows and Android can evaluate billing offline. A linked shared series has exactly one current holder; the other device saves drafts and may request a verified handover while connected. Production standalone configuration is approval-gated independently from the normal application branding. The linked production protocol remains unqualified.

## Author

[Sailesh Chikkam](https://github.com/saileshchikkam) — COUNTER-037.