# Release status and known limitations

The published public binary release remains Windows 1.0.0-rc4 (prerelease). Phase 08 source prepares 1.0.0-rc9 for qualification; stable V1.0.0 is withheld. Public source uses MIT; private overlays and records remain restricted.

## Operating model

The linked product uses one shared consecutive financial-year series and one authenticated active holder. The other device saves drafts and may request a signed handover while connected. Independent offline standalone technical qualification is supported subject to explicit reviewed business activation. Linked production issuance remains unqualified. Full device-image rollback resistance and stale shared-authority recovery remain unresolved; never activate a restored older ledger or bypass the trusted reconciliation requirements.

Ordinary application branding is independent of production approval. Practice transactions are marked explicitly; isolated approved-scope production originals have been technically verified without practice markings. The actual policy remains empty pending professional review. Approval for each business is separate from software distribution.

## Distribution and safety

- Public stable updates are discovered from the official GitHub repository using authenticated release metadata signatures and SHA-256 verification. Android retains its existing platform signing identity; Windows installation requires a verified publisher for in-app updates. No authorized Authenticode publisher credential is currently available. The public release-signing key is distinct from package signing certificates.
- Private distribution uses verified restricted/manual delivery or the existing restricted signed channel when configured. Keep private assets, data, credentials, keys and screenshots outside public Git.
- Protected account-specific Windows data folders and local recovery are supported. Encryption at rest, independent hardware backups, separate-router networking and physical printing require deployment or equipment verification. A second partition on the same SSD is not independent backup hardware.
- Preserve original PDFs, saved drafts, catalog data and trusted identities. Never convert historical practice documents into genuine tax invoices. Genuine issue requires approved business-specific scope and applicable accountant review.

See the [GST qualification checklist](PRODUCTION-CHECKLIST.md), [security reporting](../SECURITY.md), [backup and recovery](BACKUP-RECOVERY.md) and [third-party notices](windows-third-party-notices.md).