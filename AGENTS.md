# COUNTER-037 engineering guide

Billing Studio opens directly and works offline. Keep business settings, documents, databases and backups outside Git. Use synthetic data in tests and walkthroughs.

## Development workflow

- Use whichever authorized workspace provides reliable development access. Maintain one authoritative source directory and preserve the other as a backup. Synchronize safe source through `saileshchikkam/COUNTER-037` for version history.
- Keep private business data, customer records, invoice templates, databases, PDFs, backups and secrets out of Git. Use only essential checks and avoid redundant runs.
- Develop browser-first at [http://localhost:3037/](http://localhost:3037/). Finish each implementation by rebuilding or restarting as needed and verifying the application in a browser. Keep the healthy loopback server running across tasks. Codex handles the commands so the owner can open the preview directly.
- Defer native desktop packaging until final approval. Use official Material Web components and centralized navy monochromatic tokens. Keep the UI focused on billing with clear hierarchy and purposeful controls.
- Preserve GST Invoice v1.2 and the existing financial logic. Run only relevant checks and keep investigation and reporting focused.

- Keep the editor, document preview and Billing Bar available without navigating through a dashboard. Use accessible labels, visible focus, compact section headings and centralized navy theme tokens. Remove decorative cards, gradients and copy that does not help someone issue an invoice.
- Selling price includes GST. Use the versioned decimal engine and store integer paise. Preserve the separate List Price field and require an explicit action to copy it into Selling Price.
- The invoice supports 5% and 18%. Keep the two bordered rate slots, leave unused slots blank, omit inapplicable tax amounts and retain the Total row. MRP and landline are excluded.
- Keep issuance transactional and idempotent. Preserve the immutable invoice, business, party, item and tax snapshots. PDF generation and printing are recoverable operations after issuance.
- Keep preview, PDF and print on the same document model and renderer. Any change to the approved v1.2 layout needs owner review. Exercise the real SQLite and PDF paths before declaring an issue fixed.
