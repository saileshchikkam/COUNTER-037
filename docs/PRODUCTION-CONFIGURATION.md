# Production configuration and activation boundary

The source supports a separate standalone production path on both platforms. Actual production approval remains absent. The coordinated RC7 installations continue to use their existing candidate stores.

Windows opens a separately registered production data directory, requires a reviewed scope in `counter/operating.py`, explicit activation and a confirmed invoice format under the approved supplier identity. The production path validates the supported ordinary domestic goods transaction, date, HSN and GST rates before committing a number. The original renderer uses the production template version and recipient designation.

Android's `ProductionScope` defines an edition-specific, standalone reviewed scope, bound to the production ledger activation. Its actual configured approval is empty. A reviewed scope requires the supplier GSTIN and state, a distinct policy revision, the operating model, an approved starting financial year, ordinal and formatted invoice number, and the HSN-to-GST-rate mapping. Activation validates the current protected ledger, confirms the approved start and format, and binds the full policy fingerprint. Changing that approval invalidates the previous activation. The production ledger, Keystore namespace, original archive and export preference are separate from the candidate store. A new financial year initializes the approved format at its new starting number.

The qualified Android renderer accepts only a receipt committed in the production ledger, uses the recipient designation and excludes the candidate marking. Candidate receipts retain the original test mark. Cross-environment document access and enrollment into the synthetic linked protocol are rejected. The portable encrypted recovery format also identifies the environment and never restores issuance authority.

An actual reviewed policy must be supplied through an authorized per-business production configuration workflow after the owner and accountant approve the precise requirements. Do not embed private approval data in a generally distributed public artifact or commit it to Git. No current deployed policy, production key, or accountant approval is assumed.

The current linked Desktop Link protocol explicitly remains synthetic. With the shared consecutive series retained, a robust production linked deployment must establish rollback-resistant authority and safe replacement recovery before enabling its production transport. A standalone technical qualification is not a substitute for those linked-deployment requirements.

See the [accountant checklist](PRODUCTION-CHECKLIST.md), [recovery procedure](BACKUP-RECOVERY.md) and [release limitations](RELEASE-STATUS.md).
