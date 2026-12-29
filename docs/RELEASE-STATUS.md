# Release status and known limitations

**Public release [v1.0.0](https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0) is the coordinated V1.0.0 software distribution** (`COUNTER-037` Windows `x64` Setup and `COUNTER-037` Android `API 34+` APK). Public source uses the MIT license; any localized private overlays, artwork, keys, and business records remain excluded.

## Operating model

- **Standalone and Linked Billing**: Both platforms support independent offline billing (`Invoice`, `PDF`, `Archive`). When Desktop Link (`protocolVersion: 2`) connects a laptop and phone over a local Wi-Fi network or hotspot, the linked system preserves one shared sequential financial-year invoice series with one active holder at a time (`Windows` primary by default, explicit signed handover to `Phone`, sync before switching).
- **Production Authority vs Application Branding**: Ordinary application branding and software distribution are independent of tax approval. Practice transactions retain explicit practice markings (`Practice invoice` / `TEST DOCUMENT`), while genuine tax invoicing requires a reviewed business approval policy (`PRODUCTION_POLICY` + accountant GST/HSN/series sign-off). Isolated `PRODUCTION` mode is technically verified across standalone Windows, standalone Android, and paired Desktop Link (`tests/test_phase09_production_paired.py` + `InvoicePdfProbe`).
- **Rollback Limitation**: Connected peer-rollback conflict detection (`peer-rollback`), single-holder signed grants, Windows DPAPI sealing, and Android Keystore hardware-backed keys are enforced. Full offline OS/disk-image snapshot rollback resistance after authority handover remains unsupported on current hardware without dedicated monotonic NV counters; dual-offline simultaneous issuance stays disabled.

## Distribution and safety

- **Public Windows (`COUNTER-037-Setup-1.0.0-x64.exe`)**: Official manual GitHub download verified with SHA-256 checksums and Microsoft Defender (`0` threats). No commercial Authenticode publisher certificate is currently attached (`NotSigned`), so Windows in-app automatic installation (`prepare_windows`) remains gated (`state='manual'`) and directs users to verified manual installation on GitHub Releases.
- **Public Android (`COUNTER-037-1.0.0.apk`)**: Signed with the permanent public release key (`public.p12`, `cf956f05ff12b5749b62b43f0fb6159cb15c0dd3872bb360b2264e626c47efd0`, `versionCode 11`) and verified in-place on Android 14+.
- **Environment Prerequisites**: Windows volume encryption (`BitLocker`), independent offline backup media (separate from the internal drive), and business-specific GST/accountant sign-off per [PRODUCTION-CHECKLIST.md](PRODUCTION-CHECKLIST.md) remain operational responsibilities outside the software package.

See the [GST qualification checklist](PRODUCTION-CHECKLIST.md), [Phase 09 qualification matrix](audits/COUNTER-MOBILE-PHASE09.md), [security reporting](../SECURITY.md), [backup and recovery](BACKUP-RECOVERY.md), and [third-party notices](windows-third-party-notices.md).
