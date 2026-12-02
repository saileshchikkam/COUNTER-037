# Billing Studio engineering notes

| Module | Responsibility |
| --- | --- |
| `web/material.tsx` | Material Web registrations and React 18 adapters |
| `web/theme.css` | Shared navy semantic tokens, light and dark roles, and local font faces |
| `counter/web.py` | Loopback HTTP bridge, test isolation, and validated access to the billing engine |
| `counter/domain.py` | Input validation, decimal GST grouping, financial-year series, and amount in words |
| `counter/storage.py` | Draft revisions, transactional issuance, immutable snapshots, and backup verification |
| `counter/document.py` and `counter/invoice_layout.py` | Shared paginated A4 drawing for the web preview, PDF and print paths |

## Calculation policy

`inclusive-group-v1` rounds each quantity × GST-inclusive price line to integer paise, using half-up rounding. For each represented GST rate, the sum of rounded line amounts is divided by `(100 + rate) / 100` and rounded to get the taxable amount. Included GST is the difference. Interstate bills put included GST into IGST. For intrastate bills, CGST receives the extra paise in an odd group and SGST gets the remainder.

| Inclusive total | Taxable value | GST included | CGST | SGST |
| ---: | ---: | ---: | ---: | ---: |
| ₹2,000.00 | ₹1,799.84 | ₹200.16 | ₹100.08 | ₹100.08 |
| ₹6,000.00 | ₹5,399.51 | ₹600.49 | ₹300.25 | ₹300.24 |

The bridge sends paise strings to JavaScript to avoid precision loss. React formats them with BigInt. Reverse-charge and intraterritory UTGST issuance continue to use the legacy engine's validation.

## Persistence and recovery

SQLite schema 1 stays authoritative. The local bridge uses the existing store for drafts, customers, products, archive hashes, backup and restore. Issuance assigns a number and saves the business, party, item and tax snapshots in one transaction. Duplicate finalization returns the same invoice. If the PDF archive fails, **Export PDF** can retry after issuance.

The test marker guards against opening older production-capable databases in Phase 01B. The verified backup workflow preserves immutable records and rejects older sequences. A short edit autosave window may lose uncommitted changes on abrupt termination. Save draft explicitly to commit before leaving.

## Document

The supplied v1.2 PDF was rendered and measured in A4 points. The invoice grid, column sequence, original labels, totals band, tax summary and footer were restored in `v1.2-measured`. The Windows renderer uses Arial, which has compatible text metrics with the reference PDF's Liberation Sans. Earlier issued snapshots tagged `v1.2-provisional` retain their renderer. The blank-reference comparison displays the master's two rate labels. The working renderer leaves an unused rate row entirely blank and keeps Total. Test markings sit outside the original grid.

The approved master and fixed supplier profile are private local files. A separate synthetic supplier is used for browser screenshots. Test records use the TST sequence and export marked PDFs without contacting a physical printer.

## Build and verification

The installed Windows packages came from the existing APIP Bun cache. The npm lockfile pins the package versions and records the APIP lockfile's SHA-512 integrity hashes. The HTML build uses genuine Material Web custom elements, locally bundled Google Sans Flex and inline application icons. Runtime assets stay local.

The desktop wrapper is an interim Qt Chromium webview, and Electron is still blocked. The managed Windows environment allowed built UI rendering in headless Edge from a local fixture, independent HTTP handler tests and real SQLite/PDF tests. Browser access to the localhost listener and the native desktop startup remain launch gates, along with owner review and the production requirements for tax treatment and printing.
