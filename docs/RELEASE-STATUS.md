# Release status and known limitations

The published public release remains Windows 1.0.0-rc4 (prerelease). Phase 07 work has advanced locally to the `1.0.0-rc8` qualification checkpoint (`versionCode 9` Public, `versionCode 21` Private); it is not a published stable build.

## Operating model

The owner retains a consecutive shared series. An authenticated, verified holder may issue offline, while the other device retains drafts and requests a transfer upon reconnecting. Two independently issuing devices cannot safely share this sequence. An independent series would require approved business configuration, exclusive series allocation, secure retirement and reconciliation.

The Windows production store uses an explicit reviewed approval policy and activation. The default policy has no approved businesses. Its synthetic qualification test exercises the production renderer with an isolated approved fixture and checks that the resulting original lacks the test marking. Android now has a separate gated standalone production ledger and renderer. Isolated qualification uses a synthetic reviewed scope, confirms recipient designation and rejects candidate/production mixing. The actual reviewed policy remains empty. Linked protocol v2 remains synthetic-only; the linked production model is not qualified. See [production configuration](PRODUCTION-CONFIGURATION.md).

## Release gates

- Statutory and owner/accountant approval is pending. There is no claim of government certification.
- Full device-image rollback resistance and stale shared-authority recovery remain unresolved. Do not restore an older active numbering database or transfer issuance authority to a replacement without supervised verification.
- On Windows, use protected account-specific data folders and applicable encryption at rest. A second partition on the same disk is insufficient protection against hardware failure.
- Public Android must retain its dedicated release signing certificate after migration. Windows installers remain unsigned until a legitimate Authenticode certificate and timestamping are available.
- Actual physical printer, common-router networking and independent hardware backup require equipment. Local hotspot and virtual/isolated tests do not establish those particular results.
- Public GitHub Releases may be used for manually downloaded candidate updates after checking their checksum and provenance. A trusted automatic update configuration is a separate qualification step. Private artifacts and credentials are excluded from public distribution.
- Preserve original PDFs, draft and catalog data, and trusted identity. Do not automatically merge separate histories or convert historical test documents into genuine invoices.

See the [GST qualification checklist](PRODUCTION-CHECKLIST.md), [security reporting](../SECURITY.md), and [third-party notices](windows-third-party-notices.md).
