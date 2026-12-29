# Changelog

## V1.0.0 (Phase 09 — Public Release)

- Enable Desktop Link (`protocolVersion: 2`) in `PRODUCTION` store mode alongside strict cross-environment (`candidate` vs `production`) pairing/sync rejection, production template/series/issue checks, and post-activation standalone-to-linked lock in `PilotLedger.beginEnrollment`.
- Add connected `peer-rollback` financial conflict detection (`MobileLink._accept_tx`) when a reconnecting peer presents a lower ledger cursor than recorded `peerCursor`.
- Set `seedFixtureProfile: false` in `editions/private.template.json` so fresh installations start with clean unseeded business profiles (`business_profiles: 0`).
- Package, Microsoft Defender-scan (`0` threats), verify physically on Android 14+ & Windows, and publish public `COUNTER-037` **`v1.0.0`** on GitHub (`COUNTER-037-Setup-1.0.0-x64.exe` and `COUNTER-037-1.0.0.apk`).

## 1.0.0-rc9 (Phase 08 qualification)

- Separate ordinary application branding from genuine production invoice approval; practice documents retain explicit markings.
- Add official public stable release discovery, signed metadata validation and recovery-aware update checks.
- License public source under MIT. Preserve edition isolation and the existing financial safety gates.

## Phase 07 — local release preparation

- Distinguish a valid local issuance grant from online handover requests. Return committed Android invoices before subsequent authenticated synchronization.
- Restore the optional Desktop Link entry for standalone public Android. A definitively rejected first enrollment may recover its empty standalone grant; ambiguous enrollment results remain held for explicit recovery.
- Handle normal Windows parent-channel closure as expected worker shutdown.
- Add native Windows Save As, preferred export destinations and safe collision checks. Android uses the system folder picker and a structured default PDF export hierarchy.
- Reject incomplete or unsupported Windows approval scopes. Add a gated standalone Android production ledger and recipient-renderer path with separate protected storage, reviewed numbering and HSN/rate checks. Actual production approval remains absent.
- Add passphrase-encrypted Android standalone portable recovery and isolated inspection, with no automatic authority restoration.

## 1.0.0-rc7 — coordinated local candidate

Soft Precision navigation and billing refinements, saved drafts, compact customer and product workflows, and connected authority coordination.

## 1.0.0-rc4 — published Windows prerelease

Installation and recovery corrections, local billing, invoice archive and Excel reporting. See [RC4 release notes](docs/windows-rc4-release-notes.md).
