# COUNTER-037 — GST Billing Studio | Windows RC4

See the [RC4 build 5 corrections](windows-rc4-correction.md) for the current installer, approval workflow and recovery steps.

COUNTER-037 1.0.0-rc4 is the standard Windows x64 testing candidate. The approved Receipt mark appears in the desktop shell, installer, Billing Studio, favicon and default Excel report. The Soft Precision layout and startup animation are preserved.

Setup retains the RC3 fresh, reconnect and verified backup options, custom application and data folders, verified upgrade recovery, and data-preserving uninstall. The desktop and Start menu shortcut are named COUNTER-037.

The installer is unsigned. Use the supplied SHA-256 and keep Windows trust protections enabled. Use synthetic records. Production issuance remains approval-gated. The standard package contains no personalized branding or business database.

See the installation guide, third-party notices and SBOM for installation, recovery and dependency information.

Windows requires the current [Microsoft Visual C++ v14 Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). It is installed separately from Microsoft. Setup checks for the Windows runtime before installing.
