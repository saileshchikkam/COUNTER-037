# COUNTER-037 Phase 05F acceptance

**PARTIAL — four development applications installed. Production and Phase 06 gates remain open.** Private detailed recovery evidence is stored outside the public source tree.

## Handover and implementation

The existing Phase 05S closure checkout and uncommitted Antigravity work were retained. A verified recovery checkpoint was reused. Corrected actual verification fixture API fields (archive location, filename preference, reporting and Excel arguments), signed edition request shapes, diagnostic allowlist, Gradle per-flavor signing (read-only variant property), public database/backup isolation, edition validation before witness migration, private renderer fail-closed behavior and public mark tint. The separate public candidate can initialize an empty store without Android; a public phone can choose standalone setup or pair before issuing. A phone with existing standalone issued history cannot silently merge a second history. Private histories, original documents and trusted identities are preserved.

Private Windows Setup initially encountered DeleteFile error 5. Restart Manager identified the two old private processes with a mapped runtime DLL. Both SQLite write locks were available, all financial records and originals synchronized, and explicitly authorized closure affected only those processes. The first resumed Setup had an earlier skipped executable, detected by binary comparison. A normal app shutdown and clean retry completed without skipping any files. A second installer adds a shared UI/worker mutex and pre-install guard, verified by an isolated lifecycle test and normal in-place upgrade. All 412 installed files matched the final bundle. Do not ignore a locked file.

## Regression and build results

- Windows engineering 82/82; mobile consolidated 51/54 first run followed by 3/3 targeted diagnostic retries. The failures were the additional non-sensitive edition field in the exact diagnostic allowlist. All requested affected tests then passed.
- Phase05F five focused tests independently passed twice, including public clean billing, Excel, recovery, original PDF and signed edition rejection.
- 505 GST and 17 customer-first PDF filename cases passed on the JVM Kotlin harness with an explicit synthetic profile. Android presentation 10/10 and contrast 16/16 passed. Windows and Android TypeScript and shared Vite build passed.
- Isolated architecture measurements: 923.8 ms for ten Windows local invoices, 228.5 ms Windows-to-phone ten-invoice/PDF sync and 413.9 ms reverse. Previous 1061.8/136.9/408.2 ms are comparable synthetic references. Windows-to-phone increased; no real physical per-invoice convergence claim. Wake fixture 8.77 ms.
- Both Windows and both Android candidates built and installed. Windows unsigned development packages; Android signing identities differ. Public code 2 and private code 14 verified on the same physical phone. Public first-run remains empty and unpaired. Private authority and exact original document bytes verified. RC4 public release tag and old registered data are preserved.
- Private renderer files match their approved local overlay. Public packaged renderer and assets have no private branding or business profile. Public source excludes actual private configuration, keys, documents and records.

See [edition architecture](../edition-architecture.md) for build and storage layout. Detailed private preservation, package hashes, screenshot evidence and preliminary checkpoint are local to the authorized owner's recovery folder.

## Four-application acceptance

| Check | Public Windows | Public Android | Private Windows | Private Android | Evidence |
|---|---|---|---|---|---|
| Product name | PASS | PASS | PASS | PASS | Actual installed app names/headers confirmed. |
| Branding | PASS | PASS | PASS | PASS | Windows editor and Android Home verified with edition-specific marks; corrected public mobile logo rendered. |
| Application icon | PASS | PARTIAL | PASS | PARTIAL | Windows bundled icon and displayed marks verified. Android launcher packaging inspected, exhaustive launcher appearance not rechecked. |
| Startup animation | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Successful physical startup; complete animation timing and reduced-motion flow not recorded. |
| Application identity | PASS | PASS | PASS | PASS | Installed executables and application IDs distinct; APK signing fingerprints distinct. |
| Version | PASS | PASS | PASS | PASS | Actual installed version 0.6.0-dev; separate Android versionCodes 2 and 14. |
| Data namespace | PASS | PASS | PASS | PASS | Separate Windows store and witness paths, Android package-private storage, no private data copied to public. |
| Startup | PASS | PASS | PASS | PASS | Actual four installations opened and displayed UI. |
| Light theme | PASS | PASS | PASS | PASS | Corresponding light editor and Home screens observed. |
| Dark theme | PASS | PARTIAL | PARTIAL | PARTIAL | Public Windows dark editor observed; Android contrast checks passed; final private and corrected public Android dark flows not exhaustively rechecked. |
| Navigation | PASS | PARTIAL | PASS | PARTIAL | Windows editor/settings navigated; Android Home and Software Updates observed, full navigation coverage pending. |
| Billing | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Synthetic shared financial checks pass; live pilot sequence untouched, physical issuance not conducted. |
| PDF | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Public PDF render and linked original checksum tests passed; existing private originals preserved. No new physical issuance or print. |
| Invoice Book | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Synthetic list and original archive tested; private recent history visible, complete physical filtering not repeated. |
| Products | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Synthetic persistence/synchronization and empty public DB verified; physical complete CRUD not repeated. |
| Customers | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Synthetic persistence/synchronization and empty public DB verified; physical complete CRUD not repeated. |
| Reports | PARTIAL | NOT RUN | PARTIAL | NOT RUN | Windows synthetic report and Excel checks pass; no full physical Excel check. Android full reports are outside current platform feature scope. |
| Settings | PASS | PARTIAL | PASS | PARTIAL | Windows settings routes and physical Desktop Link; mobile settings/update observed, all controls not tested. |
| Offline | PARTIAL | PARTIAL | PARTIAL | PARTIAL | Windows offline synthetic billing passed, existing authenticated handover tests pass. No new live issuance; standalone phone history reconciliation restricted. |
| Restart persistence | PARTIAL | PARTIAL | PASS | PASS | Private in-place persistence and synchronized ledger verified. Public first-run retained without issued data; synthetic restart fixtures pass. |
| Backup and recovery | PARTIAL | NOT RUN | PASS | PARTIAL | Windows isolated backup/restore and verified pre-upgrade recovery. Android relies on linked recovery; no public Android full data backup workflow. |
| Update channel isolation | PASS | PASS | PASS | PASS | Edition-specific product/channel and package IDs, signed manifest regression, installed update screen; remote hosting unconfigured. |

## Cross-application acceptance

| Check | Status | Evidence |
|---|---|---|
| Public-to-public pairing | PARTIAL | Actual pinned TLS synthetic enrollment and exact PDF transfer passed; actual public apps kept unpaired for clean first run. |
| Private-to-private pairing | PASS | Existing physical enrollment retained and authenticated after guarded Windows and Android updates. |
| Cross-edition pairing rejection | PASS | Synthetic signed wrong-edition and omitted public edition enrollments rejected. |
| Cross-edition synchronization rejection | PASS | Synthetic signed mismatched edition and cross-opening witness rejected; physical malicious pairing not attempted. |
| Financial data isolation | PASS | Public Windows store/receipt/archive/customer/product/draft counts zero; public Android setup required; private record rows and original checksums preserved. |
| Simultaneous Windows installation | PASS | Both distinct installed executable paths verified. |
| Simultaneous Windows execution | PASS | Both UI processes and worker processes running together; actual windows observed. |
| Simultaneous Android installation | PASS | Both application IDs and final versionCodes verified on one handset. |
| Existing private pairing preservation | PASS | Unchanged enrollment row, authenticated signed connected status after upgrades. |
| Public clean initialization | PASS | Public Windows clean data marker and empty record counts; actual public Android shows first-run choices with zero sales and zero issued. |
| Public independent billing | PARTIAL | Windows standalone synthetic issuance/PDF/report/backup passes; public phone first-run options verified but physical issuance and standalone-history migration unverified. |
| Private independent billing | PARTIAL | Existing Windows-first single-authority tests and actual authority preservation verified. No physical invoice consumed; full rollback requirement remains blocked. |

Totals: 51 PASS, 46 PARTIAL, 0 BLOCKED, 0 FAIL, 3 NOT RUN across 100 checks. Scenario K full rollback remains a separate BLOCKED financial safety gate, not resolved by edition unification. Remaining physical router, no-data hotspot, physical printing, remote update hosting, full accessibility, simultaneous financial finalization, standalone-history recovery, owner/accountant and production approval remain open. No actual pilot invoice consumed. No binary release authorized. The public source integration uses a separate branch based on public RC4-corrections history and must pass independent builds and privacy review before publication.

## Independent source reproduction and recovery hardening

Fresh public-only Python and npm environments reproduced Windows TypeScript/Vite and PyInstaller/Inno Setup, and a separate short-path checkout reproduced the Android public Gradle release. The Windows installer default path macro and ignored generic Android assets were corrected. The final recovery review added a frozen edition manifest precedence rule and made renderer selection immutable in packaged Windows builds. Public reconnect checks the original witness ledger and identity before opening a store with invoices; billing-only restores of financial history are rejected. Six focused Phase 05F tests passed in the independent public environment, including the recovery and frozen configuration cases. Linked recovery activation and Scenario K remain incomplete.

## Final installation and source privacy

After the recovery safeguards, both Windows packages were rebuilt and installed in place using normal UI and worker shutdown. Both Setup processes returned 0 with no ignored files. All 409 public and 412 private installed payload files matched their final bundles. Both desktop applications reopened; public business setup remained blank and the private application reported Connected. The paired phone retained the original identity, no unsynchronized committed invoices, and the same numbering state. The original private PDF hashes and all protected financial rows were verified again. Four actual window/phone screenshots are stored in the owner's local evidence folder. The development preview returned HTTP 200.

The repository is public and its default branch is main. The sanitized source integration uses the existing public RC4-corrections ancestry, a distinct branch and a single reviewable outgoing commit. The staged tree contains no database, generated PDF, backup, installer, APK, local signing store, private branding or private renderer. Targeted scans of the complete staged public tree and reachable public history found no private branding or contact indicators. The only private-key marker is a deliberately invalid test fixture that verifies rejection of plaintext fallback. A masked comparison against 26 actual private checkpoint field values found only shared fictional fixture values and ordinary substring matches in code/docs; no genuine customer or business record was included. Public source was rebuilt in an independent environment. No history rewriting, main merge, or new binary release is authorized.
