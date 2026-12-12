# COUNTER-037 Windows RC4, build 5

Windows build 1.0.0.5 corrects the existing v1.0.0-rc4 prerelease. The version remains RC4. The original tagged source is 2ed6000662320a011d9d8e33be981523769298f4 and the original installer SHA-256 is 3ed8609175c2a86ba048988b58d68533f739fe36566087c2ab478621e8f4ec7d. The release links the corrected source checkpoint separately.

## Install or upgrade

1. Install the [Microsoft Visual C++ v14 Redistributable for x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) if Setup reports that it is missing. Windows 10 version 22H2 or Windows 11 x64 is required.
2. Close Billing Studio, check the download against the checksum on the release page, then run Setup. Choose the application folder and a separate fixed-drive data folder. A genuine first installation creates its own business workspace. A compatible registered workspace reconnects automatically.
3. If Setup cannot locate the registered database, choose an empty folder, reconnect to a compatible store, or restore from a verified backup. A restore must use a separate new or empty folder.
4. Open the app and complete Business Setup. Use Settings → Invoice Numbering to configure the format, optional prefix, and starting number.

Uninstall retains the data folder and backup files. Keep a verified independent backup and reconnect to the same workspace on reinstall. A restored business workspace requires renewed activation. PDF drafts and test invoices retain their markings.

## Billing approval

Use Settings → Business Profile to see the approval status. The current installers open a business workspace for setup and drafts. Official issuance requires a reviewed approval policy for the registered business followed by explicit confirmation in the app. A checkbox alone cannot grant approval.

The owner and accountant must confirm rates, HSN classifications, place of supply, invoice numbering and particulars, rounding, and statutory requirements for the actual business. The existing issue gate only supports approved ordinary domestic transactions. The earlier concern about 18% GST is still open pending the original invoice and expected discrepancy. Synthetic reconciliation confirms inclusive-tax calculation for the supplied inputs. [Production release gates](audits/V1.0-RELEASE-BLOCKERS.md)

## Trust and redistribution

Both editions use the same code and keep the applicable data registrations separate. The private edition is a local handoff. The public Standard installer uses the Receipt artwork. The installers are unsigned and Windows can display a SmartScreen reputation warning. Keep Windows protections enabled. [Microsoft SmartScreen guidance](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

[Third-party notices and corresponding source](windows-third-party-notices.md)
