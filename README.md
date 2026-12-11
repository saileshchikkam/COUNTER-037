# COUNTER-037 Billing Studio

COUNTER-037 is a Windows-first, offline GST billing workspace. React, TypeScript, Vite and Material Web provide the interface. Python, Qt and SQLite handle GST, persistence and invoices. V1.0.0-rc2 is a private, standalone Windows test release. Production issuance remains gated. See the [installation and recovery guide](docs/windows-rc2-guide.md).

## Run locally

Use the Codex **Run** action to build and launch, or reuse, [Billing Studio](http://localhost:3037/). The verified Windows development setup uses Python 3.13.2, Node 24, npm 11, the dependencies below and the owner's local `counter/document.py` and `counter/invoice_layout.py` modules. Obtain those private modules from an authorized local copy.

```powershell
python -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run dev
```

The foreground command uses the local app-data test store on port 3037. Use Ctrl+C to stop that foreground process. The Codex Run action uses a detached server and checks readiness. The private installer bundles the standalone desktop app and uses a separate test store.

## Billing workflow

1. Open **Settings** to check the supplier, default place of supply and PDF preferences.
2. In Billing Studio, enter the date, buyer details and place of supply. Use suggestions or enter information manually. The GST type must agree with the ordinary domestic place-of-supply rules handled by the app.
3. Choose 5% or 18% GST and enter the GST-inclusive selling price. **Use list price** explicitly copies the separate list price.
4. Add products, review the A4 preview and Billing Bar, and save the draft. Ctrl+S saves and Ctrl+Enter adds or updates a product.
5. Use **Finalize and Print** to issue a TST invoice and archive its marked PDF. Use **Invoice Book** to find records, open archived documents and export XLSX reports.

Products and Customers provide local catalogs and suggestions. Reports summarizes issued sales. **Settings → Data Vault** manages the document archive, backups and verified restore. Test printing uses a printable PDF.

## Development and evidence

- [Engineering notes](docs/engineering.md) cover architecture, financial contracts, environment setup, data, recovery and verification.
- [Development history](docs/development-history.md) records milestones, branch policy and known limits.
- [V0.9 release-candidate audit](docs/audits/V0.9-WINDOWS-RELEASE-CANDIDATE.md) records installation, migration, integrity and owner verification.
- [V1.0 final acceptance audit](docs/audits/V1.0-FINAL-ACCEPTANCE-AUDIT.md) covers tested behavior, the recorded security findings and remaining release gates.
- [V0.6 acceptance audit](docs/audits/V0.6-ACCEPTANCE-AUDIT.md) links to the results, defect register and GST diagnostic.

Private business and test data, renderers, invoice masters, documents, generated evidence and backups stay outside Git.
