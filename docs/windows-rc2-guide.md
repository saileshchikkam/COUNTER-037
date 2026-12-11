# COUNTER-037 V1.0.0-rc2 Windows guide

## Release notes

The private standard candidate uses the original monochrome COUNTER-037 receipt mark. The development preview retains private artwork from its local workspace. Both editions share the billing engine, document model and approved Soft Precision layout. RC2 automatically selects the supported GST split from the supplier state and applicable place of supply. Windows starts in fullscreen. Escape returns to a maximized window after an active interaction closes, and F11 toggles the window mode.

The Windows print action opens the printer dialog after issuance and verified archive publication. Print cancellation leaves the invoice and number available for reprinting. Export PDF and Excel downloads use Windows Downloads, with a separate permanent archive. Date folders use labels such as `12 - December 2026` and `11 December 2026`.

For the current candidate, see the [RC3 installer and recovery guide](windows-rc3-guide.md).

## Install privately

1. Compare the candidate SHA-256 with the adjacent checksum file. The installer is unsigned. Keep Windows trust and antivirus controls enabled.
2. Open Setup on a clean Windows test account. Choose Current user and select an application folder and a separate, dedicated test data folder on a fixed local disk. Keep the database outside cloud sync and protected Windows folders.
3. Complete Business Setup with synthetic information. Configure a test invoice starting number before issuing. Use the Start menu or the optional desktop shortcut for normal use.

## Upgrade and recover

Close Billing Studio normally and wait for saving before opening Setup. An existing registration reconnects to the same store. Setup requires a verified recovery snapshot before replacing installed files. Keep the earlier installer available until Windows acceptance passes. Uninstall removes application files and keeps business data, readable documents and backups. Reinstall from the same Windows account to reconnect.

If the registered database is unavailable, reconnect its original folder or verify the newest backup. Recover using the original environment, reconcile the latest issued record and sequence, and check canonical PDF hashes. Keep the preceding installation and any conflicting files until reconciliation is complete. Use Data Vault to keep a verified independent backup.

## Private build and edition rules

Use 64-bit CPython 3.14.11, the pinned Python requirements, the locked npm dependencies, PyInstaller 6.22.3 with hooks 2026.7 and Inno Setup 6.5.3. The audited build used setuptools 84.2.1, packaging 26.0, pefile 2024.8.26, pywin32-ctypes 0.2.3 and altgraph 0.17.4. Verify Python and Inno Setup against the vendor signature and release digest. Use `scripts/windows_build.ps1` with a fresh private output folder and the authorized RC2 renderer overlay. Use `scripts/release_inventory.py` for the CycloneDX inventory.

The standard footprint bundles `web/counter-mark.svg`, the Windows icon built from it and the approved renderer code. A private development checkout can resolve its Ganesha SVG through the same branding path. A personalized Windows production package requires explicit owner approval. Keep the renderer overlay, business configuration and build artifacts outside public Git. [Third-party notices](windows-third-party-notices.md)

The production registration and activation path is separate. The RC2 build policy has no production approval. Review [the release blockers](audits/V1.0-RELEASE-BLOCKERS.md) before operating a genuine production store.
