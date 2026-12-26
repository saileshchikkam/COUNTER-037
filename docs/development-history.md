# COUNTER-037 development history

## Current release baseline

V0.6 was developed on `codex/v0.6`, building on the original stable baseline at `d7a2770`. The V0.6 implementation and first acceptance audit were published at `66ea66c`. The merge audit verified the fast-forward path to `main` and corrected cleanup in a native PDF test that aborted during Qt shutdown. The application and financial logic were unchanged by that test correction.

## Milestones

- **Billing Studio baseline** established offline browser billing, local SQLite, GST-inclusive pricing, the approved A4 invoice, draft recovery, transactional TST issuance, archival and local backup.
- **Phase 02A** added the tax-type selector and Invoice Book. It moved SQLite to schema 2 with date indexes and separate correction and void records while preserving invoices and financial-year sequences.
- **V0.5** introduced the seven-page application, catalog memory, local suggestions, sales reports, XLSX exports, preferences and Data Vault. The authoritative test store moved to local application data after a verified copy.
- **V0.6** improved address sizing and print validation, pasted whitespace, Invoice Book scrolling and saved PDF viewing, desktop-sized catalog dialogs, mobile identity and purchase history, XLSX scopes and restore of a missing original.
- **V0.7A** protects drafts against stale browser tabs and late saves after discard, hardens scheduled backup recovery on database lock, and provisions a persistent local Python runtime for Codex Run. The [reliability audit](audits/V0.7A-RELIABILITY-AUDIT.md) records the 63-test regression, synthetic workload reconciliation and remaining operating checks.
- **V0.7B** verifies restart persistence, backup scheduling, cache-only frontend installation and the remaining browser checks. The [operational readiness audit](audits/V0.7B-OPERATIONAL-READINESS.md) tracks the 127-check crosswalk and the native and owner checks still open.
- **V0.8A** adds explicitly confirmed, financial-year-specific TST numbering, a non-reserving draft proposal, checksum-verified calendar folders for owner-readable PDFs, optional local XLSX copies and a four-panel Data Vault. See the [V0.8A audit](audits/V0.8A-NUMBERING-AND-DOCUMENTS.md).
- **V0.8B** introduces customizable test identifiers with a documented reconciliation path, consolidated Settings, a simplified Business Reports page and an original monochrome Ganesha mark. See the [V0.8B audit](audits/V0.8B-CUSTOMIZATION-AND-REPORTS.md).
- **V0.8C** applies Soft Precision across the existing pages, adds persistent Appearance controls and simplifies numbering presentation. See the [visual and regression audit](audits/V0.8C-SOFT-PRECISION.md).
- **V0.8D** restricts automatic suggestions to product description and HSN, exposes all Invoice Book filters, and adds searchable PDF copies and calendar filing for redesigned workbooks. See the [usability and document audit](audits/V0.8D-EVERYDAY-USABILITY.md).
- **V0.9** separates monthly PDFs and workbooks with checksum-verified legacy copying. The private Windows release uses the same browser frontend, a local Qt WebEngine window, and an installer that preserves isolated test data. See the [Windows guide](windows-release-candidate.md) and [acceptance audit](audits/V0.9-WINDOWS-RELEASE-CANDIDATE.md).
- **V1.0 RC2** introduces separate authenticated production and candidate stores, gated activation, automatic GST selection, explicit calendar paths, and fullscreen Windows printing from archived originals. The neutral candidate and private development preview reuse the same billing code. See the [RC2 guide](windows-rc2-guide.md) and [acceptance audit](audits/V1.0-FINAL-ACCEPTANCE-AUDIT.md).

## V0.6 verification and open items

The full applicable suite passed 58 tests. Three focused tests passed again after the final customer-history update. All seven pages were reached on the local browser fixture. The reconstructed acceptance crosswalk counted 104 passes across 127 inventoried checks, with 23 not run. It records exactly which checks used backend, browser or document-reader evidence. [Acceptance audit](audits/V0.6-ACCEPTANCE-AUDIT.md)

Native Microsoft Excel, physical printing, Windows Explorer folder display and remaining per-control browser and visual checks are pending. Finalized test records use audited void. Irreversible finalized deletion and bulk PDF ZIP were left out. The application remains a localhost TST testing release. The [18% GST diagnostic](audits/V0.6-18-PERCENT-GST-DIAGNOSTIC.md) records the cross-workflow reconciliation and the pending single-invoice question.

## Maintaining this history

Record meaningful changes to workflow, schema, numbering, calculations, templates and verification here. Link the implementation and evidence rather than duplicating logs. Keep working business data, test databases, backup manifests and generated documents in their local ignored locations.

## Phase 05F — shared product family (0.6.0-dev)

Public and private applications use shared Windows and Android source, separate manifests and branding, distinct data and protocol namespaces, and one active numbering authority per ecosystem. The private installation and financial archive remain recoverable. Public clean-source Windows and Android development builds reproduced successfully. The Windows upgrade guard prevents replacement while the private UI or worker runs; public financial recovery requires the original witness ledger. See [Phase 05F audit](audits/COUNTER-MOBILE-PHASE05F.md) and [edition architecture](edition-architecture.md). Physical acceptance and production approval remain incomplete.

## Phase 05G — product refinement (0.6.1-dev / 0.6.2-dev)

Shared design improvements, refresh and draft protection, native export notifications, GST-rate presentation, Excel formatting and signed update workflow are integrated. The original 0.6.1 physical verification is retained; 0.6.2 consolidates standalone public Android setup and recovery/edition safeguards. The local private evidence retains the recovery checkpoints and package verification. See [Phase 05G acceptance](audits/COUNTER-MOBILE-PHASE05G.md). Production and Phase 06 remain gated.
