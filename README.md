<div align="center">

<img src="docs/images/counter-mark.png" width="78" alt="COUNTER-037 receipt mark">

# COUNTER-037

**GST Billing Studio for Windows and Android**

Create invoices offline, keep the original PDFs on your devices and review sales by financial year.

[![Release](https://img.shields.io/github/v/release/saileshchikkam/COUNTER-037?style=flat-square&color=202020)](https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0)
[![MIT license](https://img.shields.io/github/license/saileshchikkam/COUNTER-037?style=flat-square&color=202020)](LICENSE)
[![Windows x64](https://img.shields.io/badge/Windows-x64-202020?style=flat-square)](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/COUNTER-037-Setup-1.0.0-x64.exe)
[![Android 14+](https://img.shields.io/badge/Android-14%2B-202020?style=flat-square)](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/COUNTER-037-1.0.0.apk)

**[Download Windows](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/COUNTER-037-Setup-1.0.0-x64.exe)**　 · 　**[Download Android](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/COUNTER-037-1.0.0.apk)**

[Installation](#installation) · [Desktop Link](#desktop-link) · [Engineering](#engineering) · [Release notes](docs/COUNTER-037-V1.0.0-RELEASE-NOTES.md)

</div>

![Windows Billing Studio with line items, GST totals and the A4 invoice side by side](docs/images/billing-studio-light.png)

## From the family counter

My family used to write GST invoices by hand. A returning customer meant writing the same details again. At the end of the month, the bills had to be tallied a second time.

I built COUNTER-037 so that entering a sale once would also produce the customer’s PDF, a searchable record and a line in the sales report. The phone can take over when the laptop is away. Everyday billing works without a cloud account.

## At the counter

| Task | How it works |
| --- | --- |
| Prepare a sale | Find a customer, reuse products by description or HSN, and enter quantities, units and GST-inclusive selling prices. Save a draft to finish later. |
| Check the tax | Review the supported 5% and 18% goods lines, including mixed-rate invoices. Supplier state and place of supply determine CGST plus SGST or IGST. |
| Finalize | Review the A4 preview and totals. Finalization validates the transaction and assigns its financial-year number. Opening a draft reserves nothing. |
| Find the original | Browse Invoice Book by month and date. Download, print or share the archived PDF. Choose export locations independently of the original archive. |
| Close the month | Review sales and GST by rate on Windows. Export Excel reports and keep readable copies organized by financial year, month and invoice date. |

### Windows

| Invoice Book · Year at a glance | Reports · Sales and GST |
| :---: | :---: |
| ![Monthly invoice calendar](docs/images/invoice-book.png) | ![Monthly sales and tax breakdown](docs/images/reports.png) |

<details>
<summary>View Billing Studio in dark mode</summary>

![Dark Windows editor beside a white A4 invoice](docs/images/billing-studio-dark.png)

</details>

### Android

<p align="center">
  <img src="docs/images/mobile-billing.png" width="768" alt="Android first launch, customer and tax entry, and the original invoice PDF"><br>
  <sub>Home　 /　 Billing Studio　 /　 PDF preview</sub>
</p>

<details>
<summary>View Invoice Book, Desktop Link and appearance settings</summary>

<p align="center">
  <img src="docs/images/mobile-records.png" width="768" alt="Android invoice history, offline billing authority and theme settings"><br>
  <sub>Invoice Book　 /　 Desktop Link　 /　 Settings</sub>
</p>

</details>

<sub>Actual application and preview captures with empty or synthetic records. Earlier builds show different navigation and environment labels. Both platforms support light and dark themes.</sub>

## Installation

| Platform | Requirements | V1.0.0 download |
| --- | --- | --- |
| Windows | Windows 10 22H2 or 11, x64 · [Visual C++ runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) | [Setup EXE · 162.5 MB](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/COUNTER-037-Setup-1.0.0-x64.exe) |
| Android | Android 14 or later · ARM64 or x86-64 | [Signed APK · 41.2 MB](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/COUNTER-037-1.0.0.apk) |

Compare the downloaded file’s SHA-256 with the [published checksums](https://github.com/saileshchikkam/COUNTER-037/releases/download/v1.0.0/SHA256SUMS-1.0.0.txt). On Windows, run `Get-FileHash` followed by the file path in PowerShell. Stop if the values differ.

- **Windows** — Run Setup and choose a fresh data folder for a new installation. The installer is unsigned, so Windows may show an unknown publisher warning. Keep Defender enabled and verify the source before continuing.
- **Android** — Open the APK in Downloads and follow Android’s installation prompt. If asked, allow installation only for the app opening the file. Choose standalone billing for one phone or pair with Windows before issuing invoices.
- **First launch** — Enter the supplier’s registered details, state, contact information and invoice preferences in Business Profile. Review the numbering format before the first sale.

**Before genuine GST billing**, confirm the supplier, invoice particulars, HSN classifications, applicable rates, series and e-invoicing obligations with your accountant. A reviewed business policy and activation are required. Practice documents remain marked. The supported scope is ordinary domestic goods. [Qualification checklist](docs/PRODUCTION-CHECKLIST.md) · [Activation guide](docs/PRODUCTION-CONFIGURATION.md)

## Desktop Link

Connect both devices to the same local network or phone hotspot. In Windows **Settings → Desktop Link**, display the pairing QR. Scan it from the matching Android screen and confirm the connection. A standalone production history requires reconciliation before linking.

```mermaid
flowchart LR
    W["Windows holds the series<br/>Phone saves drafts"] -->|Signed handover online| A["Phone holds the series<br/>Windows saves drafts"]
    A -->|Sync and return authority| W
```

Only the current holder can finalize offline. Before leaving with the phone, synchronize and confirm that it holds billing authority. Reconnect to exchange signed receipts and original PDFs. A lost connection never transfers authority by itself.

## Data protection and recovery

- **Local storage** — Each device keeps its own SQLite records. Windows restricts access to the data directory. Keep device encryption enabled and protect access to the signed-in account.
- **Financial integrity** — Transaction validation, unique numbering and request replay checks protect against duplicate finalization. Paired devices authenticate over pinned TLS, verify signed receipts and check original PDF hashes.
- **Recovery** — Use Windows Data Vault for linked records. Standalone Android offers encrypted recovery exports for inspection. Keep an independent copy off the computer. A connected peer can flag older ledger state, but restoring a complete offline device image can still reuse numbers. Stop billing and reconcile before resuming after a restore.
- **Updates** — Check Software Updates or [GitHub Releases](https://github.com/saileshchikkam/COUNTER-037/releases). Back up first and upgrade in place. Verify Windows downloads manually while publisher signing is unavailable. Android checks the existing signing identity before accepting an update.

[Backup guide](docs/BACKUP-RECOVERY.md) · [Privacy](PRIVACY.md) · [Security reporting](SECURITY.md) · [Known limitations](docs/RELEASE-STATUS.md)

## Engineering

```mermaid
flowchart TB
    R["GitHub Releases"] -. Update discovery .-> W
    R -. Update discovery .-> A
    W["Windows · React + Qt WebEngine"] --> P["Python · GST and validation"]
    A["Android · React Native"] --> K["Kotlin · GST and validation"]
    P --> D[("Windows SQLite")]
    K --> M[("Android SQLite")]
    D --> E["Qt PDF archive + Excel export"]
    M --> F["Android PDF archive + sharing"]
    P <--> L["Authenticated Desktop Link<br/>Authority · receipts · original PDFs"]
    L <--> K
```

Customer and item entry feeds the local GST engine. After review, the app validates and commits the invoice snapshot, archives the original PDF and synchronizes it when linked. Python and Kotlin implement the financial rules independently. Shared fixtures check that the two implementations agree.

| Layer | Tools and purpose |
| --- | --- |
| Desktop UI | React, TypeScript, Material Web and Vite deliver the editor inside PySide6 and Qt WebEngine. |
| Mobile UI | React Native and TypeScript handle interaction. Kotlin integrates storage, Android Keystore and native PDF rendering. |
| Records and exports | SQLite transactions preserve invoice snapshots. Qt QPdfWriter and Android PdfDocument produce PDFs. XlsxWriter generates Windows sales reports. |
| Networking | Local discovery and QR enrollment establish the peer relationship. TLS and signed messages protect exchanges. |
| Delivery | Git tracks source. PyInstaller and Inno Setup package Windows. Gradle builds Android. GitHub Releases hosts versioned downloads and checksums. |

### Verification

The V1.0.0 audit records **86 Windows regression checks**, **7 synchronization and authority checks** and **1 paired production test**. Android instrumentation covered standalone operation, production qualification and draft lifecycle. Physical Android testing covered offline issuance and PDF download. Hotspot testing verified synchronization, including a byte-identical original PDF in the coordinated test.

Separate-router and physical-printer checks remain open. [Read the qualification evidence](docs/audits/COUNTER-MOBILE-PHASE09.md)

<details>
<summary><strong>Build, test and contribute</strong></summary>

```text
counter/             Python domain, SQLite, documents and Windows runtime
web/                 React editor, Invoice Book and reporting screens
mobile/phase01a/app/ React Native UI and Android Gradle project
editions/            Edition configuration and templates
scripts/             Verification and Windows packaging
tests/               Domain, persistence and desktop regression tests
docs/                Engineering, recovery and qualification guides
```

Use Windows x64, Python 3.14, Node.js 22.11 or later and npm. For Android, install JDK 17, Android SDK 37 and NDK 28.2.13676358. Use synthetic data in a separate development store.

```powershell
git clone https://github.com/saileshchikkam/COUNTER-037.git
cd COUNTER-037
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm ci
npm run build
npm run check
npm test
npm run preview
```

From the repository root in a second terminal with the Android SDK configured, build the public debug variant. Run Metro with `npm start` in the mobile app directory for development.

```powershell
cd mobile/phase01a/app
npm ci
npm run typecheck
cd android
.\gradlew.bat :app:assemblePublicEditionDebug
```

Keep pull requests focused. Include reproduction steps, relevant tests and synthetic screenshots for visible changes. Report vulnerabilities privately through the [security policy](SECURITY.md). See [engineering notes](docs/engineering.md) for runtime details.

</details>

## Credits

Designed and developed by **[Sailesh Chikkam](https://github.com/saileshchikkam)** · [LinkedIn](https://www.linkedin.com/in/sailesh-chikkam-ba58952ab/)

[MIT License](LICENSE) · [Third-party notices](docs/windows-third-party-notices.md)
