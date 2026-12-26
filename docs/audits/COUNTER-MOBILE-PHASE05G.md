# COUNTER-037 Phase 05G acceptance

**PARTIAL — development refinement and packaging. Production release and Phase 06 remain gated.**

The 30 requirements below preserve the previous Phase 05F matrix and distinguish actual physical results from isolated synthetic verification. Phase 05G originally targeted 0.6.1-dev; the existing consolidated source checkpoint also provides 0.6.2-dev. The original four 0.6.1 packages and their physical evidence were retained. Local detailed recovery evidence, artifact hashes, screenshots and current financial checkpoint are stored outside public Git.

## Implementation and safety

- Shared Soft Precision navigation, high-contrast New invoice action, background depth, accessible labels, simplified terminology, canonical About and Software Updates version. Genuine issuance stays approval-gated, development document marks remain visible, and immutable historical profile and PDF bytes remain intact.
- Windows global refresh and Android pull-to-refresh coordinate through existing bounded signed synchronization, single-flight refresh and local read fallback. Dirty editor, saved draft and settings state survive refresh. Conflicting catalog edits are retained for explicit review.
- Native export acknowledgement follows actual file completion and checksum verification. Windows notifications expose safe Open file / Open folder actions; Android download uses MediaStore and native share. GST rate labels derive from immutable items. Excel formatting preserves cell types, totals and filtering.
- Software Updates separates edition/platform channels and verifies signed manifests, hashes, identity, compatibility and recovery. Optional checks do not require internet for billing. Windows UI and worker share an upgrade guard; no locked file may be ignored. Android uses the existing package installer and data-preserving update. The public 0.6.2 development APK initially used a different certificate; its contents were re-signed with the existing public development identity, preserving the incompatible artifact separately. A future release signing transition needs an explicit compatible migration. The private signing identity remains unchanged.
- The controlled Scenario K full-state rollback test remains a blocking financial safety limitation. Retain single active authority and authenticated handover. No public binaries, private branding, private profile, recovery snapshots or private credentials belong in public source.

## Acceptance matrix

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 01 | Application scope | PASS | Shared Windows and Android implementation for both editions; separate package and storage identities. |
| 02 | Recovery and reconciliation | PASS | Verified linked recovery inventory, live financial table equality, original PDF hashes and protected identities before upgrading; separate local evidence. |
| 03 | Developer-facing terminology | PASS | Primary billing and settings labels simplified; diagnostics retain meaningful operational information. |
| 04 | Environment and documents | PASS | Development indicators and synthetic markings retained. Finalized originals remain immutable; production approval still required. |
| 05 | Business profile and fixtures | PARTIAL | Immutable profile snapshots and fixture identification verified. Actual statutory profile requires owner review before production. |
| 06 | Finalize and new invoice | PASS | Synthetic idempotent issuance and clean replacement draft verified; unrelated drafts retained. Existing physical invoice viewed. |
| 07 | New invoice contrast | PASS | Centralized high-contrast primary action, including dark theme; physical Windows and Android observations. |
| 08 | Windows active navigation | PASS | Active contrast and selection verified in Windows light and dark themes. |
| 09 | Windows surfaces | PASS | Neutral canvas, surface hierarchy and white original invoice paper inspected. |
| 10 | Windows global refresh | PASS | Single-flight refresh preserves draft state; actual linked refresh and loopback local fallback verified. |
| 11 | Android pull refresh | PARTIAL | Physical public refresh and linked private refresh observed; retained catalog edits need owner review. |
| 12 | Shared refresh coordination | PARTIAL | Automated draft, receipt-first refresh, retry and conflict protection verified; physical catalog conflict reconciliation pending. |
| 13 | Windows notifications | PARTIAL | Actual PDF and XLSX completion, open file and file hash verified; cancellation and failure tested, full native notification matrix pending. |
| 14 | Android download and share | PASS | Actual receipt download, matching original SHA-256, native PDF preview and Android share UI verified on 0.6.1. |
| 15 | GST rates | PASS | Immutable invoice item rates rendered as compact deduplicated labels; single and mixed rates verified. |
| 16 | Excel formatting | PASS | All ten worksheets checked with typed numeric cells, centered headers and left-aligned values; actual Microsoft Excel opened report. |
| 17 | Update architecture | PARTIAL | Separate edition/platform signed channels, optional bounded foreground/background checks. Real distribution unconfigured. |
| 18 | Software Updates interface | PARTIAL | Canonical installed version and actual configuration displayed; Windows physical and signed fixture workflows verified; complete remote physical workflow unavailable. |
| 19 | Update notifications | PARTIAL | In-app notification and Android native opt-in notification/deep link implemented. Verified signed fixtures; real delivery unavailable. |
| 20 | Windows update installation | PARTIAL | Normal UI/worker shutdown and 0.6.2 Setup exit 0 on both editions; every logged destination exists (370 public/372 private), no skip or access-denied indicator, both apps restarted. Unsigned development installers; real remote handoff pending. |
| 21 | Android update installation | PARTIAL | Both 0.6.2 APKs installed in place with matching application IDs/certificates (public code 4, private code 16). Home and numbering preserved; actual remote update and standalone financial-history recovery remain gated. |
| 22 | Update security | PASS | Controlled signed manifests, invalid package/checksum/signature, edition/platform/downgrade and recovery regression checks. Real hosting gate separate. |
| 23 | About | PARTIAL | Product metadata, approved mark and canonical version implemented; Windows physical About verified, full Android screen review pending. |
| 24 | Terminology/accessibility | PARTIAL | 13 presentation assertions and 16 contrast checks; keyboard/draft safeguards. Full physical screen-reader and scaling matrix pending. |
| 25 | Regression and safety | PASS | 83 Windows tests, 50 linked/mobile plus 37 supplemental test executions (overlap), 505 GST and 17 filename parity; 13 presentation and 16 contrast. Additional checkpoint documents targeted 0.6.2 regressions. Scenario K separately blocked. |
| 26 | Physical acceptance | PARTIAL | Actual four-application 0.6.1 physical evidence retained; all four upgraded to 0.6.2, both Windows windows visible/responding and both phone Home screens checked. Catalog conflict review and controlled network/accessibility/printer checks pending. |
| 27 | Coordinated packages | PASS | Four original 0.6.1 packages retained; four 0.6.2 packages checksum verified and installed successfully. Matching Android signers, both Windows executable versions, both Android package versions and actual Home screens verified. Full 0.6.2 installed payload hash comparison not performed; 0.6.1 comparison retained. |
| 28 | Repository synchronization | PARTIAL | 237 tracked files and 162 actual checkpoint field values reviewed; no prohibited paths or private identifiers. Matches confined to setting keys, generic terms and deliberate synthetic fixtures. Existing branch only; remote result recorded separately after push. |
| 29 | Documentation | PASS | Phase 05G audit and machine-readable matrix, engineering guide and development history updated; previous Phase 05F matrix retained. |
| 30 | Closure report | PASS | Consolidated acceptance and local private preservation evidence; open gates clearly recorded. |
| G1 | Full-system rollback (Scenario K) | BLOCKED | Hardware-backed irreversible retirement not established; no simultaneous disconnected issuance. |
| G2 | Remote update hosting and Windows release signing | BLOCKED | No authorized configured distribution or trusted Windows release signing. |
| G3 | Genuine production activation | BLOCKED | Owner/accountant business profile, statutory and production approval pending. |
| G4 | Controlled physical network variants | NOT RUN | Common router, router-to-hotspot change and hotspot with mobile data disabled not repeated in this session. |
| G5 | Physical printing | NOT RUN | Existing PDF verified; physical printer not exercised. |
| G6 | Standalone phone financial recovery | BLOCKED | Existing unpaired financial history requires verified recoverable checkpoint before remote upgrade. |

Counts (36 checks): 17 PASS, 13 PARTIAL, 4 BLOCKED, 2 NOT RUN.

## Verification boundary

Actual 0.6.1 Windows and Android devices were inspected, including PDF download, native sharing, GST-rate labels and Microsoft Excel. Existing live financial records were preserved. The physical catalog conflicts remain reviewable. No live invoice was issued by the verification process. Controlled synthetic regression and the previous Phase 05F source reproduction are applicable evidence, but do not establish production readiness. Real remote hosting, full-system rollback, production profile sign-off and the outstanding physical controls remain open. Source publication is limited to the verified existing public integration branch; preserve main and RC4.

See [machine-readable matrix](COUNTER-MOBILE-PHASE05G-RESULTS.json) and [Phase 05F audit](COUNTER-MOBILE-PHASE05F.md).
