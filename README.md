# COUNTER-037 Billing Studio

COUNTER-037 V0.6 is a Windows-first, offline GST billing test workspace. React, TypeScript, Vite and Material Web provide the interface. Python, Qt and SQLite handle GST, persistence and invoices.

## Run locally

Use the Codex **Run** action to build and launch, or reuse, [Billing Studio](http://localhost:3037/). An authorized Windows checkout requires Python 3.12, Node 24, npm 11, the dependencies below, and the owner's local `counter/document.py` and `counter/invoice_layout.py` modules. Obtain those private modules from an authorized local copy.

```powershell
python -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run dev
```

The foreground command uses the local app-data test store on port 3037. Use Ctrl+C to stop that foreground process. The Codex Run action uses a detached server and checks readiness. Native Qt desktop entry points remain available for development. The browser is the supported preview for this milestone.

## Billing workflow

1. Use **Tools → Settings** to check the supplier, default place of supply and PDF preferences.
2. In Billing Studio, enter the date, buyer details and place of supply. Use suggestions or enter information manually. The GST type must agree with the ordinary domestic place-of-supply rules handled by the app.
3. Choose 5% or 18% GST and enter the GST-inclusive selling price. **Use list price** explicitly copies the separate list price.
4. Add products, review the A4 preview and Billing Bar, and save the draft. Ctrl+S saves and Ctrl+Enter adds or updates a product.
5. Use **Finalize and Print** to issue a TST invoice and archive its marked PDF. Use **Invoice Book** to find records, open archived documents and export XLSX reports.

Products and Customers provide local catalogs and suggestions. Reports summarizes issued sales. **Tools → Data Vault** manages backups and verified restore. Test printing uses a printable PDF.

## Development and evidence

- [Engineering notes](docs/engineering.md) cover architecture, financial contracts, environment setup, data, recovery and verification.
- [Development history](docs/development-history.md) records milestones, branch policy and known limits.
- [V0.6 acceptance audit](docs/audits/V0.6-ACCEPTANCE-AUDIT.md) links to the results, defect register and GST diagnostic.

Private business and test data, renderers, invoice masters, documents, generated evidence and backups stay outside Git.
