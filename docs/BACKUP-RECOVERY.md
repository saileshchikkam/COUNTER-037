# Document backup and recovery

## Windows, standalone or linked

Open Settings → Data Vault and create a verified recovery copy. For linked billing, synchronize both devices first and confirm all original PDFs and financial changes have reached the desktop. The linked recovery copy includes the database, witness ledger, certificate and integrity inventory.

Choose an independent secondary destination when available. Retain original archives and later receipts. Use the recovery inspection workflow to validate a backup in a separate folder. Do not register a stale witness as an active billing authority automatically.

## Android standalone

In Phase 07 source, open Settings → Documents and Storage → Recovery copies. Choose a distinct recovery passphrase of at least 12 characters, confirm it for a new copy, and use Android's Save As picker. The device creates a consistent SQLite snapshot, verifies the original PDF bindings, encrypts the portable archive with a password-derived AES-256-GCM key, and verifies the selected file before reporting success.

The Verify recovery copy action opens an existing file, authenticates the encrypted archive, checks its inventory, SQLite integrity, receipt continuity and original PDF bindings, and opens the reconstructed database only in an isolated read-only inspection workspace. It never installs a stale database or restores issuance authority. The encrypted file contains no Android Keystore private key. Keep the passphrase separately and remember that a lost passphrase cannot be recovered by the application.

The portable format uses independently authenticated bounded frames, a fresh salt and nonce prefix per file, and a final authenticated marker. The current implementation supports up to 512 MiB of uncompressed database and originals. Independent storage is still required for protection against device failure; a backup kept only on the same phone is insufficient.

A replacement phone or a restored older image requires explicit ledger and numbering reconciliation before billing resumes. Do not make a new authority from an uncertain backup. For paired Android, synchronize and use Windows Data Vault instead.

## Document exports

PDF and Excel downloads are separate copies. Changing an export folder cannot move, overwrite or renumber the protected original archive. Check the original checksum when reviewing recovery or a synchronized document. A cancelled picker or unavailable destination leaves the original unchanged.
