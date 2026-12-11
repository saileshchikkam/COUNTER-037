# COUNTER-037 V0.9.0-rc1 for Windows x64

## Release notes

The private release candidate opens Billing Studio in a standalone PySide6 window. Its bundled Python and Qt runtime runs on an available loopback port. The approved Soft Precision design, invoice template, GST calculation, numbering and historical records retain their existing behavior. Issuance remains limited to isolated test records.

Within `Documents`, each year contains folders such as `12 - December`. Inside each month, `Invoice PDFs` uses date folders such as `05`. `Sales Excel Sheets` holds the monthly and same-month range reports, with daily and individual invoice workbooks in date folders. `Excel Reports` holds annual, financial-year and cross-month reports. `Backup Archives` holds backups and `Recovery Copies` holds safety snapshots. The migration copies verified documents and retains the legacy archive.

## Private installation

1. Use Windows x64 and the verified private `COUNTER-037-Setup-v0.9.0-rc1-x64.exe`. Compare the installer SHA-256 against `SHA256SUMS.txt` from the same handoff. The private installer is unsigned. Windows SmartScreen or Smart App Control may restrict execution. Keep Windows protections enabled.
2. Choose the current-user installation for ordinary use. Setup lets you choose where program files go. A protected destination such as Program Files requires Windows to approve the install-for-all-users mode and authorize elevation. Use the same Windows account for setup and billing. Normal operation uses standard privileges.
3. Choose a separate, dedicated folder on a fixed local drive for the test store. The default uses the Windows local application-data folder. Use Data Vault for secondary backups on independent storage. Keep the active store away from OneDrive, network shares and removable drives.
4. Choose whether to create a desktop shortcut. Setup creates a Start menu entry and registers the candidate under Installed apps. Open COUNTER-037 and complete Business Setup. Set the test invoice starting number before issuing the first test invoice.

## Upgrade, uninstall and recovery

Close the desktop app and wait for the draft to save before starting Setup. Setup reconnects the saved location and verifies a pre-upgrade SQLite and original PDF snapshot in `Recovery Copies`. This candidate uses schema 3 and refuses incompatible databases. The original store and installer are the first recovery options if an update fails. Retain the previous verified installer until the new version opens and reconciles successfully.

Windows Installed apps removes the program and its shortcuts. The database, original invoices, reports, backups and saved store location stay in place. Reinstall with the same Windows account to reconnect. If the registered database is missing, Setup and the app stop before creating a replacement. Reconnect the original directory first. For recovery from a verified backup, confirm the snapshot includes every issued record and the latest sequence. Restore using Data Vault in an isolated test store and verify the recovered numbering and original PDF hashes before reattaching it at the registered location. A blank store cannot establish whether later invoice numbers were used. Resolve any discrepancy before attempting to reconnect or issue.

## Private build procedure

Use a clean Windows x64 checkout with the authorized private renderer overlay. Keep the renderer, local business configuration, store and all build outputs outside public Git. Use Node and the locked npm dependencies for the build only. Use 64-bit CPython 3.13.2, the project's pinned Python libraries, PyInstaller 6.22.3, pyinstaller-hooks-contrib 2026.7, altgraph 0.17.4, pefile 2024.8.26, pywin32-ctypes 0.2.3, packaging 26.0 and setuptools 80.9.0 in an isolated build environment. Verify Inno Setup 6.5.3 against its published SHA-256 and vendor digital signature. Pass the absolute paths to the pinned Python interpreter and `ISCC.exe`, and a new private output folder, to `scripts/windows_build.ps1`.

PyInstaller's one-directory bundle keeps Qt binaries and the WebEngine helper as separate files. It packages built frontend assets, Qt PDF, fonts and the private renderer. The installer does not fetch runtime components. Check the payload and embedded module manifest before handoff. Scan and hash the finished installer. If authorized signing is available, timestamp and verify applicable signatures, then regenerate the checksum after signing. See [third-party notices](windows-third-party-notices.md) and [the V0.9 acceptance audit](audits/V0.9-WINDOWS-RELEASE-CANDIDATE.md).
