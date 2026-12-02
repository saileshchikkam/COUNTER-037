# COUNTER-037 Billing Studio

Phase 01B is a test workspace for GST billing. It opens directly into the invoice editor and uses React, TypeScript, Vite and Google's Material Web 2.5.0. The existing Python engine calculates GST and manages SQLite, numbering, PDF archives and backups.

## Start the test workspace

The public checkout contains the application source. A working installation also requires the owner's local `counter/document.py` and `counter/invoice_layout.py` renderer modules. Keep those modules, the approved invoice master, and all business and customer data out of Git. Existing authorized workspaces already contain the renderer modules.

From the project folder on a Windows account that permits localhost access:

```powershell
npm run dev
```

Open [Billing Studio](http://localhost:3037/). The preview uses local assets and binds to 127.0.0.1. Press Ctrl+C in the terminal to stop it. The build is already present in this workspace. If rebuilding on another machine, install Python 3.12, Node 24 and npm 11, then run:

```powershell
python -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run build
```

`npm.cmd start` launches a Windows Chromium webview for the same web build. Its start-up could not be verified in the managed workspace, where Qt WebEngine exits during initialization. The same environment denies loopback requests from the browser even though the Python listener can bind. Electron could not be installed because the npm registry did not resolve and there was no cached Electron runtime.

## Billing workflow

1. Open **Tools → Business setup** to inspect the locally configured supplier. The supplier and party fields are independent.
2. Enter the date, place of supply and party details. **Find customer** and **Find product** open searchable dialogs.
3. Select 5% or 18% GST and enter the GST-inclusive selling price. **Use list price** copies the separate list price into the selling price.
4. Add or update products. Review the A4 preview, check the Billing Bar and use **Save draft** or **Export PDF**. Ctrl+S saves and Ctrl+Enter adds or updates a product.
5. Choose **Finalize and Print** to assign a TST invoice number and export a printable test PDF. **Open records** reopens drafts and finalized test records.

Only the Phase 01B test directory is used. Test PDFs carry a test notice and the app skips the physical print queue. The older UI remains available via `npm.cmd run start:legacy` for maintenance.

## Test data and backups

The default directory is `private/phase-01b/browser-dev`. A separate testing folder can be selected with `npm run dev -- --data-dir private/phase-01b/another-test`. The supplied supplier profile is read from the private test folder and seeded into a new local database. Test data, backups, reference documents and PDFs are excluded from Git.

**Create test backup**, **Verify test backup** and **Restore test backup** are under **Tools**. A restore checks the backup and first takes a recovery copy. The bridge refuses to open a database without the Phase 01B test marker or restore a backup containing invoices outside the TST series.

## Development

```powershell
npm.cmd run check
npm.cmd run build
npm.cmd test
```

See [Engineering notes](docs/engineering.md) for the renderer, rounding policy and storage contract.
