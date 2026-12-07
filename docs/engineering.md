# COUNTER-037 development and operations

## Architecture

- `web/main.tsx` owns route navigation and the draft lifecycle. `web/Editor.tsx`, `web/Preview.tsx` and `web/billing.ts` implement editing, rendering, autosave, API transport and download. `web/material.tsx` adapts official Material Web controls to React. `web/theme.css` defines semantic colors and local fonts.
- `web/InvoiceBook.tsx` implements calendar browsing, filtered records, archived PDF viewing and export scopes. `web/Pages.tsx` contains Products, Customers, Reports, Data Vault and Settings. `web/Suggestion.tsx` implements catalog suggestions and keyboard selection.
- `counter/web.py` serves the built UI and the local POST bridge. It binds to 127.0.0.1 and checks the request host, origin, JSON content type and billing header. Browser requests go to the same origin.
- `counter/domain.py` owns validation, financial-year numbers and decimal GST. `counter/storage.py` owns transactions, drafts, issuance, snapshots, archive integrity and backup mechanics. `counter/catalog.py` handles catalog memory, identity, suggestions and purchase history.
- `counter/invoice_book.py` provides date grouping, filtering and tax aggregates. `counter/sales.py` builds sales reports and XLSX downloads. `counter/vault.py` handles backup scheduling, secondary destinations and automatic retention.
- The private `counter/document.py` and `counter/invoice_layout.py` modules render the approved invoice. `counter/web_desktop.py` wraps the web UI for desktop development. `counter/studio.py`, `counter/widgets.py` and `counter/printing.py` support the legacy Qt path.

## Local development

The authoritative checkout for this installation is `D:\COUNTER-037`. Verify that it is current before editing. The OneDrive workspace is an older backup and has its own historical local files. Set up any replacement checkout with authorized private renderers and the correct test store before running it.

- The repository uses Material Web 2.5.0, React 18.3.1, TypeScript 5.9.3 and Vite 6.4.3. Python dependencies are pinned in `requirements.txt` to PySide6 and XlsxWriter. Use `npm.cmd ci` with the committed lockfile.
- `.codex/environments/environment.toml` defines Run. `.codex/Start-BillingStudio.ps1` verifies process identity from the store lock and the workspace argument, then reuses the server or builds and starts it. The root URL is [http://localhost:3037/](http://localhost:3037/).
- `npm.cmd run dev` builds and runs the foreground server. `npm.cmd run preview` serves an existing build. `npm.cmd run check` checks TypeScript and Python. `npm.cmd test` runs the core, bridge and isolated legacy Qt tests.
- If a browser reports connection refused, check port 3037 and the ignored launcher logs under `private/`, then use Run again. Verify the actual editor and A4 preview in the browser after the server responds. A Run action reporting success is a check at that moment, and the process may need restarting after an interruption.

## Data and financial contracts

- The default Windows store is `%LOCALAPPDATA%\COUNTER-037\browser-dev`, containing `counter.sqlite3` and invoice archives. Run can reuse the older ignored workspace-private store if the default database is absent. Use a separate permitted app-data or project-private test directory for fixtures and recovery trials.
- SQLite schema 2 is current. The additive migration from schema 1 creates Invoice Book indexes and separate test void and correction tables. Settings and user-configurable preferences live in SQLite. The release label V0.6 is separate from the package and backup manifest version fields.
- Draft revisions protect against stale writes. Issue stores the next TST financial-year number, immutable buyer and business details, items and tax results transactionally. Repeated finalization returns the original invoice. A linked correction starts a new draft. Test void records a reason and leaves the original intact.
- `inclusive-group-v1` rounds each quantity multiplied by the GST-inclusive selling price to paise, half up. Each represented rate gets its own taxable base, calculated from the summed gross using `gross × 100 ÷ (100 + rate)` and rounded half up. Included tax is gross minus taxable. Intrastate tax is split with an odd paise going to CGST. Interstate tax goes to IGST. The web bridge carries paise as strings to avoid JavaScript rounding. Unsupported tax treatments remain outside this milestone.
- Catalog matching uses normalized product attributes and conservative customer identities. Indian mobile aliases are matching keys, and international prefixes remain meaningful. Shared numbers do not merge distinct contacts. A unique prior identity can retain purchase history after an edit.

## Documents, reports and recovery

- The approved A4 template is `v1.2-measured`. The historical `v1.2-provisional` renderer remains available locally. Unused tax rows are blank and Total is retained. Drafts can retain overlong addresses, but issue and PDF export validate whether the address fits the approved recipient area.
- Issued PDFs live under the store's `invoices/` directory, grouped by financial year and invoice month. The database keeps a relative path, status and SHA-256 checksum. View and download reuse the verified original. Missing files can be recovered from a supported immutable snapshot. A checksum mismatch requires investigation against a verified copy.
- Invoice Book filters apply to saved records. Reports and sales totals use issued, non-void snapshots. Month, day, date range, filtered and individual XLSX exports are supported. Date ranges can cross months. A rate-filtered register shows whole matching invoices. Rate sheets show only their applicable rate buckets. Sales workbooks have ten sheets. The individual workbook has three. Text is written literally, and amounts and dates use typed cells.
- Data Vault creates SQLite-supported backups and verifies the manifest and archive checksums. Manual and automatic snapshots can be copied to a configured secondary local destination. An unavailable secondary is reported as incomplete even if the primary succeeded. Automatic retention preserves recent, weekly and monthly snapshots.
- Restore verifies the selected snapshot, rejects removal or modification of issued records and refuses older sequences. It creates a verified recovery copy first. A verified original from that snapshot can also supply an otherwise missing file to the safety copy before restoration. Exercise this against disposable test data.

## Evidence and release checks

Use targeted tests while developing and the applicable regression suite for release acceptance. Verify archive bytes and PDF readability for invoice work. Verify workbook structure, typed cells, full export scope and totals for export work. Browser checks use synthetic records. `scripts/v06_evidence.py` creates reproducible samples in an owner-selected ignored folder. See the [V0.6 audit](audits/V0.6-ACCEPTANCE-AUDIT.md) and [development history](development-history.md).
