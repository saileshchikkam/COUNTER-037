# COUNTER-037 Windows RC4 installation guide

See the [RC4 build 5 corrections](windows-rc4-correction.md) for the current installer, approval workflow and recovery steps.

RC4 is an unsigned Windows x64 prerelease for testing. Use Windows 10 22H2 or Windows 11 and synthetic records. The application bundles its desktop runtime.

1. Check the installer SHA-256 against the provided checksum.
2. Close every running COUNTER-037 window. Open Setup and choose an application folder.
3. Choose **Fresh installation** to create an independent test database, **Reconnect existing business data** to open a compatible candidate store, or **Restore from backup** to recover a verified candidate backup into a separate folder.
4. Keep the data folder separate from the application directory. Select the optional desktop shortcut if preferred. Start the app using **COUNTER-037**.

## Upgrade, uninstall and recover

For a compatible installation with a valid registered store, Setup verifies a recovery copy before replacing the app. Reconnect to the same store to preserve history. Setup refreshes the installation shortcuts. If Windows still displays a cached pinned icon, reopen the app from the refreshed Start menu shortcut.

Uninstall removes the application and retains the data folder, invoices and backups. On reinstall, reconnect to the same store or restore a verified backup into a new or empty folder. A backup folder contains a manifest and SQLite database. Use Data Vault to verify a candidate backup, and keep an independent copy.

Readable exports are filed by year and month under Documents, in Invoice PDFs and Sales Excel Sheets. Production issuance remains approval-gated. Keep Windows trust protections enabled.

Windows requires the current [Microsoft Visual C++ v14 Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). It is installed separately from Microsoft. Setup checks for the Windows runtime before installing.
