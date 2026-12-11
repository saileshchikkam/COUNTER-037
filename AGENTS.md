# COUNTER-037 engineering guide

Billing Studio is an offline-first GST billing application. The standard edition uses the approved Receipt mark, GST Billing Studio descriptor and Soft Precision design. Keep personalized artwork local.

## Workspace and delivery

- Inspect Git status first and preserve existing changes. Use one authoritative authorized checkout. The current working copy is `D:\COUNTER-037`. Keep the OneDrive copy as a backup.
- Synchronize safe source with `saileshchikkam/COUNTER-037` on a development branch. Owner approval is required before merging into stable `main`. Keep history intact.
- Before staging or pushing, check the index and diff for private renderer modules, invoice masters, business or customer data, SQLite databases, backups, generated PDFs and spreadsheets, logs, dependencies and secrets. Keep them outside Git. Use synthetic data for tests and demonstrations.
- Work browser-first at [http://localhost:3037/](http://localhost:3037/). Use the existing Codex Run action. For runtime changes, rebuild or restart as needed, verify the browser, and leave the healthy loopback server running.
- Distribute a Windows prerelease only with owner approval and verified redistribution requirements. Production issuance and stable release require separate approval. Preserve the test marker and TST series guards. Keep the desktop backend bound to loopback on an assigned port with per-launch request authentication. Keep development on port 3037.
- Keep development, candidate and production registration, database, archive, numbering and backup identities separate. A production approval policy requires owner and accountant sign-off and explicit activation. Never convert a store or restore across environments. Treat the registered owner's store as protected during installer checks.

## Product and financial contracts

- Keep Billing Studio as the entry page. Keep the editor, A4 preview and Billing Bar available on the same screen. Use official Material Web components, centralized navy and monochromatic tokens, accessible labels, visible focus, and compact navigation.
- Apply Soft Precision shapes through Material Web component tokens. Preserve Business Setup geometry and the square A4 document surface. Keep private visual evidence outside Git and use synthetic screenshot data.
- Preserve GST Invoice v1.2. Layout changes need owner review. Keep both bordered rate slots, leave unused slots blank, omit inapplicable amounts, and retain Total. MRP and landline are excluded.
- Prices include GST. Keep List Price separate from Selling Price and require an explicit action to copy it. Use the versioned decimal engine, half-up rounding, integer paise and the existing 5%/18% GST rules. Preserve place-of-supply validation and financial-year numbering.
- Keep issuance transactional and idempotent. Preserve issued invoice, business, buyer, item, tax, and template snapshots. Keep draft operations revision-checked and finalized test voids audited. Protect historical amounts and invoice numbers.
- Browser writes must use the last acknowledged draft revision. Require the exact saved draft for issuance. Retain discard history so delayed saves cannot recreate deleted drafts.
- Keep the TST guard active even when the visible identifier has no prefix. Require confirmation for new formats and a recorded reason for any forward adjustment to an issued series. Draft proposals must never allocate numbers. Preserve immutable identifiers, format and sequence position on restore.
- Keep draft preview and PDF generation on the shared document model. View and export issued invoices from the checksum-verified archive. Recover missing originals from a matching verified copy when available. Regeneration requires the supported historical renderer. Preserve damaged bytes for investigation.
- Keep the canonical PDF archive beside its private database. Publish readable copies from checksum-verified originals into the per-user local document directory. Exclude every generated document, database and backup from Git.
- Use the immutable invoice date for readable PDF filing. Keep optional customer names confined to private readable copies. Save a verified XLSX copy by its reporting scope before sending the same bytes to the browser.
- Keep both `Invoice PDFs` and `Sales Excel Sheets` inside each month under `Documents`. Retain legacy copies while verifying migrations. Keep multi-month reports in `Excel Reports` and protect original checksums and all invoice identifiers during recovery.
- Use explicit month/year and day/month/year labels for current readable filing. Resolve explicit desktop downloads through Windows Downloads. Print only through the checksum-verified original; cancellation is independent of issuance.
- Keep binaries and business data in separate directories. Before replacing a compatible installed version, verify a recovery backup. Uninstall must preserve the chosen data location and its contents. If a configured store is missing, offer a fresh independent store, reconnection to valid candidate data, or a verified candidate backup restored into a separate folder.
- Invoice Book, Reports and XLSX must use saved snapshots. A rate filter selects whole invoices in the register and only the matching rate bucket on rate sheets. Exclude drafts and voids from issued sales.
- Keep Data Vault on SQLite's backup API with checksum verification, recovery snapshots, and sequence protections. Test restoration and destructive operations only in disposable fixtures. Take a verified local backup before working on persistence or recovery.

## Verification and records

- Use focused checks matching the requested release scope. Exercise real SQLite, PDF or XLSX paths when changing those workflows. For Windows delivery, verify the actual packaged executable and record the installer hash and signature status.
- Keep the pinned runtime outside the checkout. Follow the private build and recovery procedure in the engineering notes when rebuilding or moving a workspace.
- Update [engineering notes](docs/engineering.md) when architecture, paths, or operating procedures change. Record milestone changes in [development history](docs/development-history.md). Keep release evidence and pending checks under [docs/audits](docs/audits).
- Use PASS, FAIL, BLOCKED and NOT RUN precisely. Keep backend, browser, document-reader and native desktop checks distinct. Never treat synthetic evidence as production approval.
- Build and audit the standard branding edition. Keep authorization, provenance and SHA-256 beside private candidates. Review the [V1.0 release gates](docs/audits/V1.0-RELEASE-BLOCKERS.md) before signing, activating or releasing a production build.
