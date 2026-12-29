# COUNTER-037 V1.0.0 Release Notes (Public Release)

Coordinated **1.0.0** public software distribution for Windows (`x64`) and Android (`API 34+`, `ARM64` + `x86_64`), Microsoft Defender-scanned cleanly (`0` threats) with verified clean initial profiles (`0` invoices, `0` drafts, `0` products, `0` customers).

See the [Phase 09 qualification matrix](audits/COUNTER-MOBILE-PHASE09.md) and [release status & known limitations](RELEASE-STATUS.md).

## Engineering Highlights in 1.0.0

- **Paired Production Protocol (`PP-09`)**: Enabled Desktop Link (`protocolVersion: 2`) in authenticated `PRODUCTION` store mode alongside strict cross-environment (`candidate` vs `production`) pairing/sync rejection, production template/series/issue validation, and explicit rejection of post-activation standalone-to-linked switching (`PilotLedger.beginEnrollment`). Verified by `tests/test_phase09_production_paired.py` (`1/1 PASS`) and Android `InvoicePdfProbe` (`standalone-qualification`, `production-qualification`, `draft-lifecycle`).
- **Connected Peer-Rollback Detection**: Added `peer-rollback` conflict detection in `counter/mobile_link.py` (`_accept_tx`) when a reconnecting peer presents a lower cursor than recorded `peerCursor`.
- **Clean Initial Profiles**: Disabled template fixture supplier seeding (`seedFixtureProfile: false`) so fresh installations initialize with zero sample supplier records (`business_profiles: 0`).
- **Shared Sequential Numbering Preserved**: Retains one shared chronological FY invoice series (`001`, `002`, ...) with single active authority handover, atomic offline local issuance on the holder, draft preservation on the non-holder, and byte-identical original PDF archival.

## Public Package Inventory & SHA-256 Checksums

Both public `1.0.0` artifacts scanned cleanly with Microsoft Defender (`MpCmdRun.exe -Scan -ScanType 3`, exit `0`, `0` threats):

| Platform | Artifact | Size (bytes) | SHA-256 | Signing / Identity |
|---|---|---:|---|---|
| Windows (`x64`) | `COUNTER-037-Setup-1.0.0-x64.exe` | 162,485,814 | `3d8d6ac70e25e7821a9b72293c4cb5f627ba7beb24df615fbb96e7d69c7a0132` | Unsigned Authenticode (`NotSigned`); verify SHA-256 manually |
| Android (`API 34+`) | `COUNTER-037-1.0.0.apk` | 41,179,897 | `ef685761c8208aa0500f3f4ae19247b6b7cfe864924aef29621046c851cf7b62` | `com.counter.mobile` v11, V2 `cf956f05ff12b5749b62b43f0fb6159cb15c0dd3872bb360b2264e626c47efd0` |

## Operational Notes & Disclosed Boundaries

- **Accountant & Tax Scope Approval**: `PRODUCTION_POLICY = None`. Legal supplier registration, GSTIN/HSN rate schedules, recipient copy wording, and e-invoicing/e-way applicability remain business-specific operational approvals per [PRODUCTION-CHECKLIST.md](PRODUCTION-CHECKLIST.md), independent of software distribution.
- **Full-Image Rollback Limit**: Dual-offline issuance from a shared series remains disabled. Unprivileged OS TPM and mobile keystore cannot physically block offline full-disk/folder snapshot rollback after authority handover; always synchronize before switching devices and never restore stale active authority snapshots.
- **Windows In-App Auto-Update**: Because the Windows installer does not carry a commercial Authenticode publisher certificate (`NotSigned`), in-app Windows automatic installation stays gated (`state='manual'`) and directs users to verified manual downloads with SHA-256 verification.
