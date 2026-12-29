# Phase 09 — Public V1.0.0 Qualification

**Verdict: Public `COUNTER-037` `v1.0.0` Windows (`COUNTER-037-Setup-1.0.0-x64.exe`) and Android (`COUNTER-037-1.0.0.apk`, `v11`) qualified and published on GitHub (`https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0`).**

## Engineering & Physical Verification Summary

- **Paired Production & Isolation (`PP-09`)**: `counter/web.py`, `counter/mobile_link.py`, `scripts/windows_entry.py`, `scripts/mobile_pilot_entry.py`, and `PilotLedger.kt` (`beginEnrollment`) verified via `tests/test_phase09_production_paired.py` (`1/1 PASS`), `scripts/verify.py` (`86/86 PASS`), `mobile.phase01a.verify_phase05s_arch` (`7/7 PASS`), and `InvoicePdfProbe` (`standalone-qualification`, `production-qualification`, `draft-lifecycle` all `PASS`).
- **Packages & Clean Profiles**: Both public `1.0.0` artifacts scanned cleanly with Microsoft Defender (`0` threats), initialized clean (`0` invoices, `0` drafts, `0` products, `0` customers, `0` supplier profiles), and passed in-place Android upgrade + standalone offline issuance + `Download PDF` + Wi-Fi hotspot Desktop Link verification on Android 14+ before clean reset.
- **Disclosed External / Hardware Boundaries**: Full offline OS/disk-image snapshot rollback resistance (`PW-08`, `PA-07`, `PP-10`), business-specific GST/accountant sign-off (`PW-09`, `PA-08`), commercial Windows Authenticode code signing (`PW-10`, `PW-14`), and unavailable separate router / physical printer (`PW-11`, `PP-08`) remain disclosed outside software defects.

See [COUNTER-037 V1.0.0 Release Notes](../COUNTER-037-V1.0.0-RELEASE-NOTES.md) and [RELEASE-STATUS.md](../RELEASE-STATUS.md).
