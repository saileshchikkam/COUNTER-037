# COUNTER-037 V1.0.0-rc3 Windows installer

RC3 corrects an installation failure when Windows retains a release-candidate data registration after the database goes missing. Setup shows three choices. Each candidate store remains isolated from production and browser development.

- **Fresh installation** creates a new independent test database in a new or empty folder. Use this if the previous application or database was deleted and you want to start over. Existing folders, data and backups remain in place.
- **Reconnect existing business data** opens a compatible release-candidate store in its original folder. Select the folder containing the Store subfolder. Setup verifies a recovery copy before relinking.
- **Restore from backup** reads the folder containing manifest.json and counter.sqlite3, verifies its database and original PDF checksums, and restores it into a separate new or empty folder. Development, production and backups with an unverified environment are rejected.

Store registration changes only after the selected operation succeeds. Uninstall removes program files and retains data and its registration. Reinstall reconnects to a registered database if it is available. For upgrades, close Billing Studio normally before opening Setup so it can create a recovery copy. Keep Windows trust protections enabled. RC3 is an unsigned private candidate and uses the existing standard edition.
