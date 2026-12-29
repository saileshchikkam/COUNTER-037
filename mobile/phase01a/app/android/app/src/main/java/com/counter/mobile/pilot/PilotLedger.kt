package com.counter.mobile.pilot

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.os.SystemClock
import android.provider.Settings
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.UUID
import kotlin.math.abs

internal val india: ZoneId = ZoneId.of("Asia/Kolkata")
internal data class Reading(val utc: Long, val uptime: Long, val boot: Int) {
    fun day(): LocalDate = Instant.ofEpochMilli(utc).atZone(india).toLocalDate()
}
internal fun canonicalJson(value: Any?): String = when (value) {
    null, JSONObject.NULL -> "null"
    is JSONObject -> {
        val keys = value.keys().asSequence().toList().sorted()
        keys.joinToString(",", "{", "}") { k -> JSONObject.quote(k) + ":" + canonicalJson(value.get(k)) }
    }
    is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") { i -> canonicalJson(value.get(i)) }
    is String -> JSONObject.quote(value)
    is Boolean, is Int, is Long -> value.toString()
    is Number -> JSONObject.numberToString(value)
    else -> JSONObject.quote(value.toString())
}

internal fun fiscalYear(day: LocalDate): Int = if (day.monthValue < 4) day.year - 1 else day.year
internal fun number(ordinal: Long): String = ordinal.toString().padStart(3, '0')
internal fun fyLabel(year: Int): String = "${(year % 100).toString().padStart(2, '0')}-${((year + 1) % 100).toString().padStart(2, '0')}"
internal fun defaultNumberingConfig(year: Int): JSONObject = JSONObject()
    .put("year", year).put("revision", 1).put("initial", 1L).put("padding", 3).put("pad", true)
    .put("use_prefix", false).put("prefix", "").put("use_year", false).put("separator", "-").put("head", "").put("reason", "")
internal fun formatInvoiceNumber(ordinal: Long, config: JSONObject): String {
    val head = config.optString("head", "")
    val pad = config.optBoolean("pad", true)
    val width = if (pad) config.optInt("padding", 3).coerceIn(1, 6) else 1
    val value = head + ordinal.toString().padStart(width, '0')
    require(Regex("[A-Z0-9/-]{1,16}").matches(value)) { "This format exceeds the 16-character invoice-number limit." }
    return value
}

internal data class Endpoint(val host: String, val port: Int, val pin: String)
internal data class Enrollment(val epoch: String, val endpoint: Endpoint, val ready: Boolean)

internal class PilotLedger(
    private val context: Context,
    private val readClock: () -> Reading = {
        Reading(System.currentTimeMillis(), SystemClock.elapsedRealtime(),
            Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, -1))
    },
    keys: PilotKeys? = null,
    databaseName: String? = null,
    private val productionScope: ProductionScope? = ProductionScope.configured(),
) : SQLiteOpenHelper(context, databaseName ?: if (productionScope == null) BuildConfig.DB_NAME else BuildConfig.DB_NAME + ".production", null, 4) {
    val productionMode = productionScope != null
    private val keys = keys ?: PilotKeys(if (productionMode) "counter-mobile-production-1" else "counter-mobile-pilot")
    private val allowStandalone = BuildConfig.ALLOW_STANDALONE_PROFILE || productionMode

    init {
        check(!productionMode || (databaseName != BuildConfig.DB_NAME && this.keys.namespace.startsWith("counter-mobile-production-"))) {
            "Production billing requires a separate ledger and protected key namespace."
        }
    }

    override fun onOpen(db: SQLiteDatabase) {
        super.onOpen(db)
        val stored = saved(db, "billing-environment") ?: "candidate"
        check(stored == if (productionMode) "production" else "candidate") {
            "The ledger belongs to a different billing environment. Preserve its records."
        }
    }
    private data class State(
        val enrollment: Enrollment, val fence: String, val tag: String, val seed: Long, val ack: Long,
        val reading: Reading, val catalogue: Long,
    )
    private data class AuthorityInfo(
        val holder: String, val revision: Long, val grantId: String, val desktopPub: String,
        val pendingTarget: String, val handoverGrant: String,
    )

    override fun onConfigure(db: SQLiteDatabase) {
        db.setForeignKeyConstraintsEnabled(true)
        db.execSQL("PRAGMA synchronous=FULL")
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("""CREATE TABLE authority(
            id INTEGER PRIMARY KEY CHECK(id=1),epoch TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT NULL,
            pin TEXT NOT NULL,ready INTEGER NOT NULL CHECK(ready IN(0,1)),fence TEXT NOT NULL,tag TEXT NOT NULL,
            seed INTEGER NOT NULL,ack INTEGER NOT NULL,utc INTEGER NOT NULL,uptime INTEGER NOT NULL,
            boot INTEGER NOT NULL,catalogue INTEGER NOT NULL)""")
        createBillingTables(db)
        db.execSQL("CREATE TABLE fiscal(year INTEGER PRIMARY KEY,next_ordinal INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE local_intent(id INTEGER PRIMARY KEY CHECK(id=1),uuid TEXT NOT NULL,day TEXT NOT NULL)")
        db.execSQL("CREATE TABLE retained_drafts(uuid TEXT PRIMARY KEY,day TEXT NOT NULL)")
        db.execSQL("""CREATE TABLE invoices(
            cursor INTEGER PRIMARY KEY,id TEXT UNIQUE NOT NULL,year INTEGER NOT NULL REFERENCES fiscal(year),
            ordinal INTEGER NOT NULL,source TEXT NOT NULL,day TEXT NOT NULL,digest TEXT UNIQUE NOT NULL,
            record TEXT NOT NULL,UNIQUE(year,ordinal))""")
        createLibraryTables(db)
        createAuthorityV2Tables(db)
        writeValue(db, "billing-environment", if (productionMode) "production" else "candidate")
    }

    private fun createBillingTables(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE mobile_billing (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    }

    private fun createLibraryTables(db: SQLiteDatabase) {
        db.execSQL("""CREATE TABLE mobile_catalog(kind TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,
            search TEXT NOT NULL,sort TEXT NOT NULL,pending INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(kind,id))""")
        db.execSQL("CREATE INDEX mobile_catalog_order ON mobile_catalog(kind,sort,id)")
        db.execSQL("CREATE TABLE mobile_archive(id TEXT PRIMARY KEY)")
        db.execSQL("CREATE INDEX mobile_invoice_day ON invoices(day,cursor DESC)")
        db.execSQL("CREATE INDEX mobile_invoice_year_day ON invoices(year,day,cursor DESC)")
    }

    private fun createAuthorityV2Tables(db: SQLiteDatabase) {
        db.execSQL("""CREATE TABLE IF NOT EXISTS authority_state(
            id INTEGER PRIMARY KEY CHECK(id=1),holder TEXT NOT NULL CHECK(holder IN('desktop','phone')),
            revision INTEGER NOT NULL,grant_id TEXT NOT NULL,desktop_pub TEXT NOT NULL DEFAULT '',
            pending_target TEXT NOT NULL DEFAULT '',handover_grant TEXT NOT NULL DEFAULT '')""")
        db.execSQL("""CREATE TABLE IF NOT EXISTS mobile_conflicts(
            id TEXT PRIMARY KEY,kind TEXT NOT NULL,detail TEXT NOT NULL,detected_at TEXT NOT NULL)""")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        check(oldVersion in 1..3 && newVersion == 4) { "Unrecognized billing database. Preserve the files for recovery." }
        if (oldVersion < 3) {
            if (oldVersion == 1) createBillingTables(db)
            createLibraryTables(db)
            for (kind in listOf("products", "customers")) {
                val legacy = JSONArray(saved(db, kind) ?: "[]")
                for (index in 0 until legacy.length()) putCatalog(db, kind, legacy.getJSONObject(index))
            }
            db.rawQuery("SELECT value FROM mobile_billing WHERE key LIKE 'catalog-queue:%'", null).use {
                while (it.moveToNext()) {
                    val change = JSONObject(it.getString(0))
                    if (!change.has("id")) putCatalog(db, change.getString("kind"),
                        JSONObject(change.getJSONObject("value").toString()).put("id", change.getString("op")).put("pending", true), true)
                }
            }
            val archives = JSONArray(saved(db, "archived") ?: "[]")
            for (index in 0 until archives.length()) db.execSQL("INSERT OR IGNORE INTO mobile_archive VALUES(?)",
                arrayOf(archives.getString(index)))
        }
        createAuthorityV2Tables(db)
        if (db.rawQuery("SELECT 1 FROM authority WHERE id=1", null).use { it.moveToFirst() }
            && !db.rawQuery("SELECT 1 FROM authority_state WHERE id=1", null).use { it.moveToFirst() }) {
            db.execSQL("INSERT INTO authority_state VALUES(1,'phone',0,'legacy-v1','','','')")
        }
    }

    private fun putCatalog(db: SQLiteDatabase, kind: String, row: JSONObject, pending: Boolean = false) {
        require(kind in setOf("products", "customers"))
        val id = row.getString("id")
        require(UUID.fromString(id).toString() == id)
        val fields = if (kind == "products") listOf("description", "hsn") else listOf("name", "gstin", "mobile", "address")
        val search = fields.joinToString(" ") { row.optString(it) }.lowercase(java.util.Locale.ROOT)
        val sort = row.optString(fields.first()).lowercase(java.util.Locale.ROOT)
        db.execSQL("""INSERT INTO mobile_catalog VALUES(?,?,?,?,?,?) ON CONFLICT(kind,id) DO UPDATE SET
            body=excluded.body,search=excluded.search,sort=excluded.sort,pending=excluded.pending""",
            arrayOf<Any>(kind,id,row.toString(),search,sort,if (pending) 1 else 0))
    }

    private fun activeProfile(db: SQLiteDatabase): JSONObject =
        saved(db, "business-profile")?.let(::JSONObject) ?: if (productionMode) BillRules.emptyProfile(true) else BillRules.profile()

    private fun profileRevision(db: SQLiteDatabase): Long =
        saved(db, "business-profile-revision")?.toLong()
            ?: if (BuildConfig.EDITION_ID == "public") 0L else 1L

    fun previewBill(input: JSONObject): BillRules.Invoice {
        val db = readableDatabase
        return BillRules.invoice(input, activeProfile(db), profileRevision(db))
    }

    private fun saved(db: SQLiteDatabase, key: String): String? =
        db.rawQuery("SELECT value FROM mobile_billing WHERE key=?", arrayOf(key)).use { row ->
            if (row.moveToFirst()) row.getString(0) else null
        }

    private fun writeValue(db: SQLiteDatabase, key: String, value: String) {
        db.execSQL("INSERT INTO mobile_billing VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            arrayOf(key, value))
    }

    private fun blankBill(db: SQLiteDatabase): JSONObject = JSONObject().put("id", UUID.randomUUID().toString()).put("date", businessDay())
        .put("supply", activeProfile(db).getString("state")).put("party", JSONObject()).put("items", JSONArray()).put("revision", 0)

    fun newBill(): JSONObject = blankBill(readableDatabase)

    private fun retireCommittedDraft(db: SQLiteDatabase, id: String) {
        // Retire the completed editable record. The immutable receipt retains its full snapshot.
        db.execSQL("DELETE FROM mobile_billing WHERE key=?", arrayOf("draft:" + id))
        if (saved(db, "draft")?.let(::JSONObject)?.optString("id") != id) return
        val next = blankBill(db)
        writeValue(db, "draft", next.toString())
        writeValue(db, "draft:" + next.getString("id"), next.toString())
        writeValue(db, "retired-draft", id)
    }

    private fun currentDraft(): JSONObject {
        val db = readableDatabase
        val existing = saved(db, "draft")?.let(::JSONObject)
        if (existing != null && !db.rawQuery("SELECT 1 FROM invoices WHERE id=?", arrayOf(existing.getString("id")))
                .use { it.moveToFirst() }) return existing
        return write { writable ->
            val active = saved(writable, "draft")?.let(::JSONObject)
            if (active != null) {
                if (writable.rawQuery("SELECT 1 FROM invoices WHERE id=?", arrayOf(active.getString("id"))).use { it.moveToFirst() })
                    retireCommittedDraft(writable, active.getString("id"))
            } else {
                val blank = blankBill(writable)
                writeValue(writable, "draft", blank.toString())
                writeValue(writable, "draft:" + blank.getString("id"), blank.toString())
            }
            JSONObject(checkNotNull(saved(writable, "draft")))
        }
    }

    fun saveBill(raw: String) = write { db ->
        require(raw.length <= 450_000) { "This draft exceeds the supported size." }
        val draft = JSONObject(raw)
        val id = draft.getString("id")
        require(UUID.fromString(id).toString() == id) { "Invalid draft ID." }
        val exists = db.rawQuery("SELECT 1 FROM invoices WHERE id=?", arrayOf(id)).use { it.moveToFirst() }
        if (!exists) {
            writeValue(db, "draft:" + id, raw)
            writeValue(db, "draft", raw)
        }
    }

    fun saveAppearance(mode: String) = write { db ->
        require(mode in setOf("light", "dark", "system")) { "Choose an appearance." }
        writeValue(db, "appearance", mode)
    }

    fun freshBill() = write { db ->
        db.execSQL("DELETE FROM mobile_billing WHERE key LIKE 'draft:%' AND NOT ($meaningfulDraft)")
        val blank = newBill()
        writeValue(db, "draft:" + blank.getString("id"), blank.toString())
        writeValue(db, "draft", blank.toString())
    }

    fun recoveryInvoices(): List<String> {
        val db = readableDatabase
        val local = requireState(db)
        check(standaloneAuthority(db, local)) { "For a linked phone, synchronize and create recovery copies in Windows Data Vault." }
        validateFence(db, local)
        return db.rawQuery("SELECT id FROM invoices WHERE json_extract(record,'$.billing')=2 ORDER BY cursor", null)
            .use { rows -> buildList { while (rows.moveToNext()) add(rows.getString(0)) } }
    }

    fun recordPortableUpdateRecovery(summary: JSONObject) = write { db ->
        val local = requireState(db)
        check(!productionMode && standaloneAuthority(db, local)) { "Standalone update recovery requires a practice ledger." }
        val (cursor, head) = validateFence(db, local)
        check(summary.getString("environment") == "candidate" && summary.getLong("receipts") == cursor &&
            summary.getString("ledgerHash") == head && summary.getString("stateHash") == portableStateHash(db)) {
            "The verified recovery copy is no longer current."
        }
        writeValue(db, "portable-update-recovery", JSONObject().put("stateHash", summary.getString("stateHash"))
            .put("checked", Instant.now().toString()).toString())
    }

    fun recoverySnapshot(destination: java.io.File) {
        recoveryInvoices()
        check(!destination.exists())
        // SQLite creates a consistent standalone file including WAL-committed records.
        writableDatabase.execSQL("VACUUM INTO ?", arrayOf(destination.absolutePath))
    }

    fun hasInvoice(id: String): Boolean = readableDatabase.rawQuery(
        "SELECT 1 FROM invoices WHERE id=?", arrayOf(id)
    ).use { it.moveToFirst() }

    fun deleteDraft(id: String) = write { db ->
        require(UUID.fromString(id).toString() == id) { "Invalid draft ID." }
        check(!db.rawQuery("SELECT 1 FROM invoices WHERE id=?", arrayOf(id)).use { it.moveToFirst() }) {
            "Issued invoices cannot be deleted."
        }
        db.execSQL("DELETE FROM mobile_billing WHERE key=?", arrayOf("draft:" + id))
        if (saved(db, "draft")?.let(::JSONObject)?.optString("id") == id) {
            val next = blankBill(db)
            writeValue(db, "draft", next.toString())
            writeValue(db, "draft:" + next.getString("id"), next.toString())
            writeValue(db, "retired-draft", id)
        }
    }

    fun resumeBill(id: String) = write { db ->
        require(UUID.fromString(id).toString() == id) { "Invalid draft ID." }
        check(!db.rawQuery("SELECT 1 FROM invoices WHERE id=?", arrayOf(id)).use { it.moveToFirst() }) {
            "This draft was already finalized."
        }
        val raw = checkNotNull(saved(db, "draft:$id")) { "The saved draft is unavailable." }
        writeValue(db, "draft", raw)
    }

    private val meaningfulDraft = """key LIKE 'draft:%' AND
        (json_array_length(json_extract(value,'$.items')) > 0 OR
        EXISTS (SELECT 1 FROM json_each(json_extract(mobile_billing.value,'$.party')) WHERE trim(coalesce(value,'')) <> '')) AND
        NOT EXISTS (SELECT 1 FROM invoices WHERE id=json_extract(mobile_billing.value,'$.id'))"""

    private fun draftPage(db: SQLiteDatabase, offset: Int): JSONObject {
        val rows = JSONArray()
        db.rawQuery("SELECT value FROM mobile_billing WHERE $meaningfulDraft ORDER BY rowid DESC LIMIT 26 OFFSET ?",
            arrayOf(offset.toString())).use {
            while (it.moveToNext()) {
                val draft = JSONObject(it.getString(0))
                rows.put(JSONObject().put("id", draft.getString("id")).put("date", draft.getString("date"))
                    .put("customer", draft.optJSONObject("party")?.optString("name") ?: "")
                    .put("itemCount", draft.optJSONArray("items")?.length() ?: 0))
            }
        }
        val more = rows.length() > 25
        if (more) rows.remove(25)
        return JSONObject().put("rows", rows).put("more", more)
    }

    fun queueCatalog(kind: String, raw: String, target: String?, revision: String?, archive: Boolean? = null) = write { db ->
        require(kind in setOf("products", "customers") && raw.length <= 3000) { "Invalid catalog change." }
        check(saved(db, "billing") == "2") { "Pair with the Phase 02 desktop before editing the library." }
        val values = JSONObject(raw)
        val id = UUID.randomUUID().toString()
        val local = state(db)
        if (local != null && standaloneAuthority(db, local)) {
            validateFence(db, local)
            val current = target?.let {
                db.rawQuery("SELECT body FROM mobile_catalog WHERE kind=? AND id=? AND pending=0",
                    arrayOf(kind, it)).use { row -> if (row.moveToFirst()) JSONObject(row.getString(0)) else null }
            }
            check(target == null || current != null && current.optString("revision") == revision) {
                "The catalog record changed. Review the latest version."
            }
            val entry = if (archive != null) {
                checkNotNull(current).put("archived", archive)
            } else {
                val checked = if (kind == "products") BillRules.catalogProduct(values) else BillRules.catalogCustomer(values)
                checked.put("archived", current?.optBoolean("archived") ?: false)
            }
            entry.put("id", target ?: id).put("revision", id).put("pending", false)
            putCatalog(db, kind, entry)
            return@write
        }
        val change = JSONObject().put("op", id).put("kind", kind).put("value", values)
        if (target != null) change.put("id", target).put("revision", revision)
        if (archive != null) change.put("archive", archive)
        writeValue(db, "catalog-queue:" + id, change.toString())
        if (target == null) {
            val pending = JSONObject(values.toString()).put("id", id).put("pending", true)
            putCatalog(db, kind, pending, true)
        }
    }

    private fun queuedCatalog(db: SQLiteDatabase): JSONArray {
        val values = JSONArray()
        db.rawQuery("SELECT value FROM mobile_billing WHERE key LIKE 'catalog-queue:%' ORDER BY rowid LIMIT 12", null)
            .use { rows -> while (rows.moveToNext()) values.put(JSONObject(rows.getString(0))) }
        return values
    }

    fun issueBill(raw: JSONObject, source: String, requestedProfile: JSONObject? = null,
                  requestedRevision: Long = 1): JSONObject {
        val db = readableDatabase
        val original = db.rawQuery("SELECT record FROM invoices WHERE id=?", arrayOf(raw.getString("id"))).use {
            if (it.moveToFirst()) JSONObject(it.getString(0)) else null
        }
        val profile = original?.optJSONObject("profile") ?: requestedProfile?.let(BillRules::validatedProfile) ?: activeProfile(db)
        val revision = original?.optLong("profileRevision", 1) ?: if (requestedProfile != null) requestedRevision else profileRevision(db)
        val bill = BillRules.invoice(raw, profile, revision)
        val id = bill.draft.getString("id")
        return issue(id, bill.draft.getString("date"), source, bill)
    }

    private fun state(db: SQLiteDatabase): State? = db.rawQuery(
        "SELECT epoch,host,port,pin,ready,fence,tag,seed,ack,utc,uptime,boot,catalogue FROM authority WHERE id=1", null,
    ).use { row ->
        if (!row.moveToFirst()) null else State(
            Enrollment(row.getString(0), Endpoint(row.getString(1), row.getInt(2), row.getString(3)),
                row.getInt(4) == 1), row.getString(5), row.getString(6), row.getLong(7), row.getLong(8),
            Reading(row.getLong(9), row.getLong(10), row.getInt(11)), row.getLong(12),
        )
    }

    fun enrollment(): Enrollment? = state(readableDatabase)?.enrollment
    fun businessDay(): String = readClock().day().toString()

    fun beginEnrollment(endpoint: Endpoint): Enrollment = write { db ->
        check(!(productionMode && saved(db, "standalone-mode") == "1")) {
            "Standalone production billing cannot switch directly to Desktop Link after activation."
        }
        val existing = state(db)
        if (existing != null) {
            if (!existing.enrollment.ready && existing.enrollment.endpoint.pin.isEmpty()) {
                val (cursor, _) = validateFence(db, existing)
                val localCatalog = db.rawQuery("SELECT 1 FROM mobile_catalog WHERE pending=0 LIMIT 1", null)
                    .use { it.moveToFirst() }
                check(cursor == 0L && !localCatalog &&
                    ((!productionMode && saved(db, "standalone-mode") == "1") || saved(db, "public-setup-unenrolled") == "1")) {
                    "This phone already has standalone billing history. Preserve it and arrange explicit reconciliation before pairing."
                }
                db.execSQL("UPDATE authority SET host=?,port=?,pin=? WHERE id=1",
                    arrayOf<Any>(endpoint.host, endpoint.port, endpoint.pin))
                writeValue(db, "public-setup-unenrolled", "0")
                return@write existing.enrollment.copy(endpoint = endpoint)
            }
            check(!existing.enrollment.ready && existing.enrollment.endpoint.pin == endpoint.pin) {
                "This authority already has a desktop identity. Explicit recovery is required."
            }
            validateFence(db, existing)
            db.execSQL("UPDATE authority SET host=?,port=? WHERE id=1", arrayOf<Any>(endpoint.host, endpoint.port))
            return@write existing.enrollment.copy(endpoint = endpoint)
        }
        val epoch = UUID.randomUUID().toString()
        val fence = UUID.randomUUID().toString()
        keys.createIdentity()
        keys.createFence(fence)
        db.execSQL("INSERT INTO authority VALUES(1,?,?,?,?,0,?,?,1,0,0,0,-1,1)",
            arrayOf<Any>(epoch, endpoint.host, endpoint.port, endpoint.pin, fence, keys.tag(fence, epoch, 0, ZERO)))
        Enrollment(epoch, endpoint, false)
    }

    fun restoreRejectedInitialEnrollment(attempted: Endpoint) = write { db ->
        val local = requireState(db)
        val auth = authorityState(db)
        val (cursor, _) = validateFence(db, local)
        val standalone = saved(db, "standalone-mode") == "1"
        check(BuildConfig.ALLOW_STANDALONE_PROFILE && !local.enrollment.ready &&
            local.enrollment.endpoint == attempted && auth.holder == "phone" &&
            auth.grantId == (if (standalone) "android-standalone" else "legacy-v1") &&
            auth.pendingTarget.isEmpty() && cursor == 0L &&
            !db.rawQuery("SELECT 1 FROM mobile_catalog LIMIT 1", null).use { it.moveToFirst() }) {
            "The pairing checkpoint requires explicit recovery."
        }
        db.execSQL("UPDATE authority SET host='',port=0,pin='' WHERE id=1")
        writeValue(db, "public-setup-unenrolled", if (standalone) "0" else "1")
    }

    fun finishEnrollment(reply: JSONObject, desktopPublicKey: String = "") = write { db ->
        val local = requireState(db)
        check(!local.enrollment.ready) { "Enrollment is complete." }
        validateFence(db, local)
        val reading = trustedReading(reply, local)
        val seed = reply.getLong("seed")
        check(seed == 1L || seed == 6L || seed == 235L) { "The numbering configuration could not be verified." }
        val auth = reply.optJSONObject("authority")
        val holder = auth?.optString("holder", "phone")?.takeIf { it in setOf("desktop", "phone") } ?: "desktop"
        val rev = auth?.optLong("revision", 1L) ?: 1L
        val grantId = auth?.optString("grantId", "desktop-primary") ?: "desktop-primary"
        db.execSQL("UPDATE authority SET ready=1,seed=?,utc=?,uptime=?,boot=? WHERE id=1",
            arrayOf<Any>(seed, reading.utc, reading.uptime, reading.boot))
        db.execSQL("INSERT OR REPLACE INTO authority_state VALUES(1,?,?,?,?,?,'')",
            arrayOf<Any>(holder, rev, grantId, desktopPublicKey, ""))
        writeValue(db, "standalone-mode", "0")
        writeValue(db, "billing", "2")
    }

    fun activateStandalone() = write { db ->
        require(allowStandalone) { "Standalone setup is unavailable for this billing environment." }
        val existing = state(db)
        if (existing != null) {
            check(!existing.enrollment.ready && existing.enrollment.endpoint.pin.isEmpty()) {
                "This phone is already linked with Desktop Link."
            }
            val (cursor, _) = validateFence(db, existing)
            if (standaloneAuthority(db, existing)) return@write
            check(saved(db, "public-setup-unenrolled") == "1" && cursor == 0L &&
                !db.rawQuery("SELECT 1 FROM mobile_catalog LIMIT 1", null).use { it.moveToFirst() }) {
                "The standalone authority requires explicit recovery."
            }
            val clock = readClock()
            db.execSQL("UPDATE authority SET utc=?,uptime=?,boot=? WHERE id=1",
                arrayOf<Any>(clock.utc, clock.uptime, clock.boot))
            db.execSQL("INSERT OR REPLACE INTO authority_state VALUES(1,'phone',1,'android-standalone','','','')")
            writeValue(db, "public-setup-unenrolled", "0")
            writeValue(db, "standalone-mode", "1")
            writeValue(db, "billing", "2")
            return@write
        }
        val clock = readClock()
        val epoch = UUID.randomUUID().toString()
        val fence = UUID.randomUUID().toString()
        keys.createIdentity()
        keys.createFence(fence)
        db.execSQL("INSERT INTO authority VALUES(1,?,'',0,'',0,?,?,1,0,?,?,?,1)",
            arrayOf<Any>(epoch, fence, keys.tag(fence, epoch, 0, ZERO), clock.utc, clock.uptime, clock.boot))
        db.execSQL("INSERT OR REPLACE INTO authority_state VALUES(1,'phone',1,'android-standalone','','','')")
        writeValue(db, "standalone-mode", "1")
        writeValue(db, "billing", "2")
    }

    fun saveStandaloneProfile(raw: String) = write { db ->
        require(allowStandalone) { "Business Profile editing belongs on Desktop for this edition." }
        val local = state(db)
        if (local?.enrollment?.ready == true) {
            error("Business Profile is managed from Desktop once paired with Desktop Link.")
        }
        val parsed = JSONObject(raw)
        if (!parsed.has("series") || parsed.optString("series").isEmpty()) parsed.put("series", if (productionMode) "INV" else "TST")
        val validated = BillRules.validatedProfile(parsed, productionMode)
        productionScope?.let {
            require(it.approves(validated)) { "This supplier has no reviewed production approval." }
            writeValue(db, "production-activation", "")
        }
        val nextRev = if (saved(db, "business-profile") == null) 1L else profileRevision(db) + 1L
        writeValue(db, "business-profile", validated.toString())
        writeValue(db, "business-profile-revision", nextRev.toString())
        val activeDraft = saved(db, "draft")?.let(::JSONObject)
        if (activeDraft != null && activeDraft.optString("supply").isEmpty() && activeDraft.optJSONArray("items")?.length() == 0) {
            activeDraft.put("supply", validated.getString("state"))
            writeValue(db, "draft", activeDraft.toString())
            writeValue(db, "draft:" + activeDraft.getString("id"), activeDraft.toString())
        }
    }

    fun setReadableCustomerNames(enabled: Boolean) = write { db ->
        require(allowStandalone) { "Filename preferences synchronize from Desktop in this edition." }
        val local = state(db)
        check(local == null || !local.enrollment.ready || authorityState(db).holder == "phone") {
            "Change filename preferences on Desktop when Desktop is linked."
        }
        writeValue(db, "readable-customer-names", if (enabled) "1" else "0")
    }

    fun quarantine() = keys.quarantine()

    fun issueLocal(): JSONObject {
        check(!productionMode) { "Production invoices require complete financial details." }
        val (id, day) = write { db ->
            db.rawQuery("SELECT uuid,day FROM local_intent", null).use { row ->
                if (row.moveToFirst()) return@write row.getString(0) to row.getString(1)
            }
            val id = UUID.randomUUID().toString()
            val day = readClock().day().toString()
            db.execSQL("INSERT INTO local_intent VALUES(1,?,?)", arrayOf(id, day))
            id to day
        }
        return issue(id, day, "phone")
    }

    fun clearLocal() = write { db ->
        val today = businessDay()
        db.execSQL("""INSERT OR IGNORE INTO retained_drafts
            SELECT uuid,day FROM local_intent WHERE day<>? AND uuid NOT IN (SELECT id FROM invoices)""",
            arrayOf(today))
        db.execSQL("DELETE FROM local_intent WHERE uuid IN (SELECT id FROM invoices UNION SELECT uuid FROM retained_drafts)")
    }

    fun publicKey(): String = keys.publicKey()
    fun sign(payload: ByteArray): String = keys.sign(payload)

    private fun activeNumbering(db: SQLiteDatabase, year: Int): JSONObject {
        saved(db, "numbering-config:$year")?.let { return JSONObject(it) }
        val scope = productionScope ?: return defaultNumberingConfig(year)
        if (year <= scope.firstYear) return defaultNumberingConfig(year)
        val original = saved(db, "numbering-config:${scope.firstYear}")?.let(::JSONObject)
            ?: defaultNumberingConfig(scope.firstYear)
        val prefix = original.optString("prefix", "").takeIf { original.optBoolean("use_prefix") && it.isNotEmpty() }
        val yearLabel = fyLabel(year).takeIf { original.optBoolean("use_year") }
        val separator = original.optString("separator", "-")
        val parts = listOfNotNull(prefix, yearLabel)
        return original.put("year", year).put("initial", 1L).put("revision", 1).put("reason", "")
            .put("head", if (parts.isEmpty()) "" else parts.joinToString(separator) + separator)
    }

    private fun lastOrdinalForYear(db: SQLiteDatabase, year: Int): Long =
        db.rawQuery("SELECT max(ordinal) FROM invoices WHERE year=?", arrayOf(year.toString()))
            .use { if (it.moveToFirst() && !it.isNull(0)) it.getLong(0) else 0L }

    private fun validateNumberingConfig(year: Int, raw: JSONObject, active: JSONObject, lastOrd: Long): JSONObject {
        val padding = raw.optInt("padding", active.optInt("padding", 3))
        require(padding in 1..6) { "Choose a minimum of 1 to 6 digits." }
        val pad = raw.optBoolean("pad", active.optBoolean("pad", true))
        val usePrefix = raw.optBoolean("use_prefix", active.optBoolean("use_prefix", false))
        val useYear = raw.optBoolean("use_year", active.optBoolean("use_year", false))
        val separator = raw.optString("separator", active.optString("separator", "-"))
        require(separator in setOf("", "-", "/")) { "Choose a hyphen, slash or no separator." }
        val prefixRaw = raw.optString("prefix", active.optString("prefix", "")).trim().uppercase(java.util.Locale.ROOT)
        val prefix = if (usePrefix) prefixRaw else ""
        require(!usePrefix || Regex("[A-Z][A-Z0-9-]{0,9}").matches(prefix)) {
            "Use a prefix starting with a letter, with up to ten letters, digits or hyphens."
        }
        val parts = listOfNotNull(prefix.takeIf { it.isNotEmpty() }, fyLabel(year).takeIf { useYear })
        val head = if (parts.isEmpty()) "" else parts.joinToString(separator) + separator
        require(!head.startsWith("TST/")) { "Choose a prefix outside the existing TST format." }
        val initial = raw.optString("initial", active.optLong("initial", 1L).toString()).trim().toLongOrNull()
            ?: throw IllegalArgumentException("Enter a positive starting number.")
        require(initial in 1L..9999999999999999L) { "Enter a positive starting number." }
        val reason = raw.optString("reason", "").trim()
        require(reason.length <= 500) { "Reconciliation reason must be 500 characters or fewer." }
        val floor = maxOf(1L, lastOrd + 1L)
        if (lastOrd > 0L) {
            val sameFormat = head == active.optString("head", "") &&
                pad == active.optBoolean("pad", true) &&
                padding == active.optInt("padding", 3) &&
                usePrefix == active.optBoolean("use_prefix", false) &&
                prefix == active.optString("prefix", "") &&
                useYear == active.optBoolean("use_year", false) &&
                separator == active.optString("separator", "-")
            require(sameFormat) { "An active financial year keeps its existing format." }
            require(initial >= floor) { "Cannot move the sequence backward below ${formatInvoiceNumber(floor, active)}." }
            if (initial > floor) require(reason.length >= 5) { "Provide a reconciliation reason (at least 5 characters) to skip invoice numbers forward." }
        }
        val candidate = JSONObject()
            .put("year", year).put("revision", active.optInt("revision", 1) + 1)
            .put("initial", initial).put("padding", padding).put("pad", pad)
            .put("use_prefix", usePrefix).put("prefix", prefix).put("use_year", useYear)
            .put("separator", separator).put("head", head).put("reason", reason)
        formatInvoiceNumber(maxOf(initial, floor), candidate)
        return candidate
    }

    private fun authorityState(db: SQLiteDatabase): AuthorityInfo = db.rawQuery(
        "SELECT holder,revision,grant_id,desktop_pub,pending_target,handover_grant FROM authority_state WHERE id=1", null,
    ).use { row ->
        if (row.moveToFirst()) AuthorityInfo(
            row.getString(0), row.getLong(1), row.getString(2),
            row.getString(3), row.getString(4), row.getString(5),
        ) else {
            val init = AuthorityInfo("phone", 0L, "legacy-v1", "", "", "")
            db.execSQL("INSERT OR IGNORE INTO authority_state VALUES(1,'phone',0,'legacy-v1','','','')")
            init
        }
    }

    private fun verifyDesktopSignature(desktopPubB64: String, payload: JSONObject, signatureB64: String) {
        check(desktopPubB64.isNotBlank()) { "Desktop verification key is missing. Reconnect Desktop Link." }
        val key = java.security.KeyFactory.getInstance("EC").generatePublic(
            java.security.spec.X509EncodedKeySpec(android.util.Base64.decode(desktopPubB64, android.util.Base64.DEFAULT))
        )
        val verifier = java.security.Signature.getInstance("SHA256withECDSA")
        verifier.initVerify(key)
        verifier.update(canonicalJson(payload).toByteArray(Charsets.UTF_8))
        check(verifier.verify(android.util.Base64.decode(signatureB64, android.util.Base64.DEFAULT))) {
            "Desktop authority signature could not be verified."
        }
    }

    private fun recordConflict(db: SQLiteDatabase, kind: String, detail: String) {
        val id = hash((kind + "|" + detail).toByteArray(Charsets.UTF_8)).take(24)
        db.execSQL("INSERT OR IGNORE INTO mobile_conflicts VALUES(?,?,?,?)",
            arrayOf(id, kind, detail, Instant.now().toString()))
    }

    private fun hasConflicts(db: SQLiteDatabase): Boolean = db.rawQuery(
        "SELECT 1 FROM mobile_conflicts LIMIT 1", null,
    ).use { it.moveToFirst() }

    private fun waitingAndroidUploads(db: SQLiteDatabase): Long = db.rawQuery(
        """SELECT COUNT(*) FROM invoices i LEFT JOIN mobile_archive a ON a.id=i.id
        WHERE json_extract(i.record,'$.originalSource')='android-v1' AND a.id IS NULL""", null,
    ).use { if (it.moveToFirst()) it.getLong(0) else 0L }

    fun recordDesktopKey(pubB64: String) = write { db ->
        if (pubB64.isBlank()) return@write
        authorityState(db)
        db.execSQL("UPDATE authority_state SET desktop_pub=? WHERE id=1", arrayOf(pubB64))
    }

    fun requestHandover(target: String) = write { db ->
        val local = requireState(db)
        check(local.enrollment.ready) { "Pair with Desktop Link first." }
        check(!hasConflicts(db)) { "Resolve Desktop Link financial conflicts before switching billing." }
        val auth = authorityState(db)
        if (target.isEmpty()) {
            db.execSQL("UPDATE authority_state SET pending_target='' WHERE id=1")
            return@write
        }
        check(target in setOf("phone", "desktop")) { "Unsupported billing target." }
        check(auth.holder != target) { "That device already holds active billing authority." }
        if (target == "desktop") {
            check(waitingAndroidUploads(db) == 0L) { "Wait for pending Android PDFs to upload before returning billing to Windows." }
        }
        db.execSQL("UPDATE authority_state SET pending_target=? WHERE id=1", arrayOf(target))
    }

    private fun productionActive(db: SQLiteDatabase): Boolean {
        val scope = productionScope ?: return false
        return scope.approves(activeProfile(db)) && saved(db, "production-activation") == scope.approvalId
    }

    fun activateProduction(confirmed: Boolean) = write { db ->
        val scope = checkNotNull(productionScope) { "Production approval is not configured." }
        require(confirmed && scope.approves(activeProfile(db))) { "Confirm the reviewed production business and numbering scope." }
        val local = requireState(db)
        check((standaloneAuthority(db, local) || local.enrollment.ready) && !hasConflicts(db))
        val (cursor, _) = validateFence(db, local)
        requireRunningClock(db, local, readClock())
        val year = fiscalYear(readClock().day())
        require(year >= scope.firstYear && (cursor > 0L || year == scope.firstYear)) {
            "Reconcile the approved starting financial year before first production issuance."
        }
        val config = activeNumbering(db, scope.firstYear)
        require(config.optLong("initial", 1L) == scope.firstOrdinal &&
            formatInvoiceNumber(scope.firstOrdinal, config) == scope.firstNumber) {
            "Confirm the reviewed starting invoice number and format in Invoice Settings."
        }
        writeValue(db, "production-activation", scope.approvalId)
    }

    fun saveNumbering(raw: String): JSONObject = write { db ->
        val request = JSONObject(raw)
        require(request.optBoolean("confirmed", false)) { "Confirm the numbering review before saving." }
        val auth = authorityState(db)
        check(!hasConflicts(db)) { "Resolve financial conflicts before changing numbering." }
        check(auth.holder == "phone") { "Windows holds active billing authority. Edit Invoice Settings on Windows or switch billing to Phone first." }
        val year = request.optInt("year", fiscalYear(readClock().day()))
        val active = activeNumbering(db, year)
        val expectedRev = request.optInt("revision", active.optInt("revision", 1))
        require(expectedRev == active.optInt("revision", 1)) { "The numbering configuration changed. Refresh and try again." }
        val lastOrd = lastOrdinalForYear(db, year)
        val updated = validateNumberingConfig(year, request, active, lastOrd)
        productionScope?.let { scope ->
            check(!productionActive(db) && lastOrd == 0L && year == scope.firstYear &&
                updated.optLong("initial") == scope.firstOrdinal &&
                formatInvoiceNumber(scope.firstOrdinal, updated) == scope.firstNumber) {
                "This numbering change requires a separate reviewed production scope."
            }
        }
        writeValue(db, "numbering-config:$year", updated.toString())
        updated
    }

    fun exchange(nonce: String, updateRecovery: Boolean = false): JSONObject {
        val db = readableDatabase
        val local = requireState(db)
        check(local.enrollment.ready) { "Finish enrollment first." }
        val (cursor, digest) = validateFence(db, local)
        val auth = authorityState(db)
        val events = JSONArray()
        db.rawQuery("SELECT record,digest FROM invoices WHERE cursor>? ORDER BY cursor LIMIT 16",
            arrayOf(local.ack.toString())).use { rows ->
            while (rows.moveToNext()) {
                events.put(JSONObject().put("record", rows.getString(0)).put("digest", rows.getString(1)))
            }
        }
        val cachedOriginals = JSONArray()
        val originals = Originals(context)
        db.rawQuery("SELECT id FROM invoices WHERE json_extract(record,'$.originalSource')='windows-v1'", null).use { rows ->
            while (rows.moveToNext()) {
                val id = rows.getString(0)
                if (originals.present(id)) cachedOriginals.put(id)
            }
        }
        val reply = JSONObject().put("epoch", local.enrollment.epoch).put("cursor", cursor)
            .put("head", digest).put("ack", local.ack).put("ackDigest", at(db, local.ack))
            .put("events", events).put("nonce", nonce).put("billing", 2).put("authorityProtocol", 2)
            .put("edition", BuildConfig.EDITION_ID)
            .put("mode", if (productionMode) "production" else "candidate")
            .put("catalogChanges", queuedCatalog(db))
            .put("cachedDesktopOriginals", cachedOriginals)
            .put("authority", JSONObject().put("holder", auth.holder).put("revision", auth.revision)
                .put("grantId", auth.grantId).put("cursor", cursor).put("head", digest))
        if (updateRecovery) reply.put("updateRecovery", true)
        if (auth.handoverGrant.isNotBlank()) {
            val savedGrant = JSONObject(auth.handoverGrant)
            if (savedGrant.optString("kind") == "promote-ack") reply.put("handoverAck", savedGrant)
            else reply.put("handoverGrant", savedGrant)
        } else if (auth.pendingTarget == "phone" && auth.holder == "desktop") {
            val ready = JSONObject().put("kind", "ready").put("epoch", local.enrollment.epoch)
                .put("grantId", UUID.randomUUID().toString())
                .put("sender", "desktop").put("recipient", "phone")
                .put("fromRevision", auth.revision).put("revision", auth.revision + 1)
                .put("cursor", cursor).put("head", digest)
            val sig = keys.sign(canonicalJson(ready).toByteArray(Charsets.UTF_8))
            reply.put("handoverReady", JSONObject(ready.toString()).put("signature", sig))
        } else if (auth.pendingTarget == "desktop" && auth.holder == "phone") {
            reply.put("requestSwitchToWindows", true)
        }
        reply.put("catalogRevision", saved(db, "catalog-revision") ?: "")
            .put("libraryProtocol", 1).put("libraryCursor", saved(db, "library-cursor")?.toLong() ?: 0L)
            .put("archiveCursor", saved(db, "archive-cursor")?.toLong() ?: 0L)
            .put("profileProtocol", 1).put("profileRevision", profileRevision(db))
        if (BuildConfig.EDITION_ID == "public" && saved(db, "business-profile") != null) {
            reply.put("profile", activeProfile(db))
        }
        try {
            val clock = readClock()
            requireRunningClock(db, local, clock)
            val day = clock.day()
            if (saved(db, "billing") == "2") {
                if (auth.holder == "phone") {
                    reply.put("authorityNext", JSONObject().put("day", day.toString())
                        .put("ordinal", next(db, local, fiscalYear(day))))
                }
                reply.put("numberingConfig", activeNumbering(db, fiscalYear(day)))
            }
        } catch (_: IllegalStateException) {
            // Synchronization can restore a trusted clock without advertising a number.
        }
        return reply
    }

    fun acknowledge(reply: JSONObject, endpoint: Endpoint): Boolean = write { db ->
        val local = requireState(db)
        val initialCursor = validateFence(db, local).first
        var (cursor, head) = validateFence(db, local)
        var auth = authorityState(db)
        val remoteMode = reply.optString("mode", "")
        if (remoteMode.isNotEmpty()) {
            check(remoteMode == if (productionMode) "production" else "candidate") {
                "Cross-environment synchronization is not allowed."
            }
        } else {
            check(!productionMode) { "Production Desktop Link requires a matching production desktop." }
        }
        val desktopCursor = reply.getLong("cursor")
        val desktopHead = reply.getString("head")
        val lastDesktopCursor = saved(db, "desktop-cursor")?.toLong() ?: 0L
        if (lastDesktopCursor > 0L && desktopCursor < lastDesktopCursor) {
            recordConflict(db, "peer-rollback", "Desktop checkpoint rolled back from $lastDesktopCursor to $desktopCursor.")
            throw WitnessRejected()
        }
        val acked: Long
        if (desktopCursor <= cursor) {
            if (desktopCursor !in local.ack..cursor || at(db, desktopCursor) != desktopHead) {
                recordConflict(db, "chain-fork", "Desktop checkpoint $desktopCursor differs from phone ledger.")
                throw WitnessRejected()
            }
            acked = desktopCursor
        } else {
            val events = reply.optJSONArray("desktopEvents")
            if (events == null || desktopCursor !in cursor..(cursor + events.length() + 10000L)) {
                throw WitnessRejected()
            }
            var curCursor = cursor
            var curHead = head
            for (i in 0 until events.length()) {
                val entry = events.getJSONObject(i)
                val raw = entry.getString("record")
                val digest = entry.getString("digest")
                check(hash(raw.toByteArray(Charsets.UTF_8)) == digest) { "Desktop invoice digest mismatch." }
                val rec = JSONObject(raw)
                if (productionMode) {
                    check(!rec.optBoolean("synthetic", false) &&
                        rec.optString("templateVersion") == BillRules.PRODUCTION_TEMPLATE) {
                        "Only verified production invoices may synchronize into a production ledger."
                    }
                }
                val c = rec.getLong("cursor")
                val id = rec.getString("id")
                val year = rec.getInt("year")
                val ordinal = rec.getLong("ordinal")
                val day = rec.getString("date")
                val existingId = db.rawQuery("SELECT cursor,digest FROM invoices WHERE id=?", arrayOf(id)).use { row ->
                    if (row.moveToFirst()) row.getLong(0) to row.getString(1) else null
                }
                if (existingId != null) {
                    if (existingId.first == c && existingId.second == digest) continue
                    recordConflict(db, "uuid-content-mismatch", "Conflicting invoice $id received from desktop.")
                    throw WitnessRejected()
                }
                if (rec.optInt("billing") == 2) {
                    val dupNum = db.rawQuery(
                        "SELECT id FROM invoices WHERE year=? AND ordinal=? AND json_extract(record,'$.billing')=2",
                        arrayOf(year.toString(), ordinal.toString()),
                    ).use { row -> if (row.moveToFirst()) row.getString(0) else null }
                    if (dupNum != null) {
                        recordConflict(db, "duplicate-invoice-number", "Duplicate invoice ${rec.optString("number")} in $year.")
                        throw WitnessRejected()
                    }
                }
                if (c <= curCursor) {
                    if (at(db, c) == digest) continue
                    recordConflict(db, "chain-fork", "Conflicting record at cursor $c.")
                    throw WitnessRejected()
                }
                check(c == curCursor + 1L && rec.getString("previous") == curHead) {
                    "Incomplete desktop event stream at cursor $c."
                }
                val currentFiscalNext = db.rawQuery("SELECT next_ordinal FROM fiscal WHERE year=?", arrayOf(year.toString())).use { row ->
                    if (row.moveToFirst()) row.getLong(0) else 0L
                }
                db.execSQL("INSERT INTO fiscal VALUES(?,?) ON CONFLICT(year) DO UPDATE SET next_ordinal=excluded.next_ordinal",
                    arrayOf<Any>(year, maxOf(currentFiscalNext, ordinal + 1L)))
                db.execSQL("INSERT INTO invoices VALUES(?,?,?,?,?,?,?,?)",
                    arrayOf<Any>(c, id, year, ordinal, rec.getString("source"), day, digest, raw))
                retireCommittedDraft(db, id)
                curCursor = c
                curHead = digest
            }
            if (!reply.optBoolean("hasMoreEvents", false)) {
                if (curCursor != desktopCursor || curHead != desktopHead) {
                    recordConflict(db, "chain-fork", "Desktop head mismatch after event sync.")
                    throw WitnessRejected()
                }
            }
            if (curCursor > cursor) {
                val fence = UUID.randomUUID().toString()
                keys.createFence(fence)
                val tag = keys.tag(fence, local.enrollment.epoch, curCursor, curHead)
                db.execSQL("UPDATE authority SET fence=?,tag=? WHERE id=1", arrayOf(fence, tag))
                keys.removeFence(local.fence)
                cursor = curCursor
                head = curHead
            }
            acked = curCursor
        }
        writeValue(db, "desktop-cursor", maxOf(lastDesktopCursor, desktopCursor).toString())

        if (reply.optInt("billing") == 2) {
            val rawProfile = reply.getJSONObject("profile")
            val revision = reply.optLong("profileRevision", 1)
            if (BuildConfig.EDITION_ID == "public" && rawProfile.optString("name").isEmpty()) {
                writeValue(db, "billing", "2")
            } else {
                val incoming = BillRules.validatedProfile(rawProfile)
                val current = profileRevision(db)
                check(revision >= current) { "The desktop business profile is older than the approved profile." }
                if (revision == current && saved(db, "business-profile") != null) {
                    val old = activeProfile(db)
                    check(incoming.keys().asSequence().all { incoming.getString(it) == old.getString(it) }) {
                        "The business profile changed without a new revision."
                    }
                }
                writeValue(db, "business-profile", incoming.toString())
                writeValue(db, "business-profile-revision", revision.toString())
                writeValue(db, "billing", "2")
            }
            val page = reply.optJSONObject("libraryPage")
            if (page != null) {
                var offset = saved(db, "library-cursor")?.toLong() ?: 0L
                val rows = page.getJSONArray("rows")
                check(rows.length() <= 60)
                for (index in 0 until rows.length()) {
                    val row = rows.getJSONArray(index)
                    val kind = row.getString(0)
                    val id = row.getString(1)
                    val sequence = row.getLong(3)
                    check(kind in setOf("products", "customers") && sequence > offset)
                    if (row.isNull(2)) db.execSQL("DELETE FROM mobile_catalog WHERE kind=? AND id=? AND pending=0", arrayOf(kind,id))
                    else {
                        val body = row.getJSONObject(2)
                        check(body.getString("id") == id)
                        putCatalog(db, kind, body)
                    }
                    offset = sequence
                }
                check(page.getLong("cursor") >= offset && page.getLong("head") >= page.getLong("cursor"))
                writeValue(db, "library-cursor", page.getLong("cursor").toString())
                writeValue(db, "library-head", page.getLong("head").toString())
            } else {
                // An old desktop can still be used by the current installed pilot.
                for (kind in listOf("products", "customers")) reply.optJSONArray(kind)?.let { array ->
                    db.execSQL("DELETE FROM mobile_catalog WHERE kind=? AND pending=0", arrayOf(kind))
                    for (index in 0 until array.length()) putCatalog(db, kind, array.getJSONObject(index))
                }
                writeValue(db, "library-cursor", "0")
                writeValue(db, "library-head", "0")
            }
            writeValue(db, "catalog-revision", reply.optString("catalogRevision"))
            reply.optJSONObject("preferences")?.let { prefs ->
                if (prefs.has("readableCustomerNames")) {
                    writeValue(db, "readable-customer-names", if (prefs.optBoolean("readableCustomerNames", true)) "1" else "0")
                }
            }
            reply.optJSONObject("numberingConfig")?.let { incCfg ->
                val incYear = incCfg.optInt("year", -1)
                val incRev = incCfg.optInt("revision", 0)
                if (incYear in 1999..2099 && incRev >= 1) {
                    val active = activeNumbering(db, incYear)
                    if (incRev > active.optInt("revision", 1)) {
                        runCatching {
                            val updated = validateNumberingConfig(incYear, JSONObject(incCfg.toString()).put("revision", active.optInt("revision", 1)), active, lastOrdinalForYear(db, incYear))
                            updated.put("revision", incRev)
                            writeValue(db, "numbering-config:$incYear", updated.toString())
                        }
                    }
                }
            }
            reply.optJSONObject("numberingRequest")?.let { req ->
                val reqYear = req.optInt("year", -1)
                if (reqYear in 1999..2099) {
                    val active = activeNumbering(db, reqYear)
                    if (req.optInt("baseRevision", -1) == active.optInt("revision", 1)) {
                        runCatching {
                            val updated = validateNumberingConfig(reqYear, req, active, lastOrdinalForYear(db, reqYear))
                            writeValue(db, "numbering-config:$reqYear", updated.toString())
                        }
                    }
                }
            }
            reply.optJSONObject("archivePage")?.let { archives ->
                val ids = archives.getJSONArray("ids")
                check(ids.length() <= 200 && archives.getLong("cursor") >= (saved(db, "archive-cursor")?.toLong() ?: 0L))
                for (index in 0 until ids.length()) db.execSQL("INSERT OR IGNORE INTO mobile_archive VALUES(?)", arrayOf(ids.getString(index)))
                writeValue(db, "archive-cursor", archives.getLong("cursor").toString())
            }
            reply.optJSONArray("archived")?.let { archives ->
                for (index in 0 until archives.length()) db.execSQL("INSERT OR IGNORE INTO mobile_archive VALUES(?)", arrayOf(archives.getString(index)))
            }
            reply.optJSONObject("catalogReplies")?.let { results ->
                for (op in results.keys()) {
                    val change = saved(db, "catalog-queue:" + op) ?: continue
                    val result = results.getJSONObject(op)
                    if (result.optBoolean("saved") && result.has("seq") &&
                        (saved(db, "library-cursor")?.toLong() ?: 0L) < result.getLong("seq") && page != null) continue
                    val pending = JSONObject(change)
                    if (!pending.has("id")) db.execSQL("DELETE FROM mobile_catalog WHERE kind=? AND id=? AND pending=1",
                        arrayOf(pending.getString("kind"), op))
                    val resolution = saved(db, "catalog-resolution:" + op)
                    if (!result.optBoolean("saved")) {
                        if (resolution == null) writeValue(db, "catalog-conflict:" + op,
                            JSONObject(change).put("error", result.getString("error")).toString())
                        else {
                            val original = JSONObject(checkNotNull(saved(db, "catalog-conflict:" + resolution)))
                            original.put("error", result.getString("error")).remove("resolutionPending")
                            writeValue(db, "catalog-conflict:" + resolution, original.toString())
                        }
                    } else if (resolution != null) {
                        db.execSQL("DELETE FROM mobile_billing WHERE key=?", arrayOf("catalog-conflict:" + resolution))
                    }
                    db.execSQL("DELETE FROM mobile_billing WHERE key IN (?,?)",
                        arrayOf("catalog-queue:" + op, "catalog-resolution:" + op))
                }
            }
        }

        // Authority promotion & two-phase handover state transitions.
        var needsAnotherRound = cursor > initialCursor
        val remoteAuth = reply.optJSONObject("authority")
        if (remoteAuth != null && auth.handoverGrant.isNotBlank()
            && remoteAuth.optString("holder") == "desktop"
            && remoteAuth.optLong("revision") >= auth.revision) {
            db.execSQL("UPDATE authority_state SET handover_grant='' WHERE id=1")
            auth = authorityState(db)
        }
        reply.optJSONObject("authorityPromotion")?.let { promo ->
            if (auth.revision == 0L && auth.holder == "phone" && !reply.optBoolean("hasMoreEvents", false)
                && cursor == desktopCursor && head == desktopHead) {
                val promoUnsigned = JSONObject().put("kind", "promote").put("epoch", local.enrollment.epoch)
                    .put("grantId", promo.getString("grantId")).put("from", "phone").put("to", "desktop")
                    .put("fromRevision", 0).put("revision", 1).put("cursor", cursor).put("head", head)
                verifyDesktopSignature(auth.desktopPub, promoUnsigned, promo.getString("signature"))
                val ackPayload = JSONObject().put("kind", "promote-ack").put("epoch", local.enrollment.epoch)
                    .put("grantId", promo.getString("grantId")).put("from", "phone").put("to", "desktop")
                    .put("revision", 1).put("cursor", cursor).put("head", head)
                val ackSig = keys.sign(canonicalJson(ackPayload).toByteArray(Charsets.UTF_8))
                val fullAck = JSONObject(ackPayload.toString()).put("signature", ackSig).toString()
                db.execSQL("UPDATE authority_state SET holder='desktop',revision=1,grant_id=?,pending_target='',handover_grant=? WHERE id=1",
                    arrayOf(promo.getString("grantId"), fullAck))
                auth = authorityState(db)
                needsAnotherRound = true
            }
        }
        reply.optJSONObject("handoverRequest")?.let { req ->
            if (req.optString("target") == "phone" && auth.holder == "desktop") {
                db.execSQL("UPDATE authority_state SET pending_target='phone' WHERE id=1")
                needsAnotherRound = true
            }
        }
        reply.optJSONObject("handoverGrant")?.let { grant ->
            if (grant.optString("to") == "phone" && auth.holder == "desktop"
                && !reply.optBoolean("hasMoreEvents", false) && cursor == desktopCursor && head == desktopHead) {
                val expectedRev = auth.revision + 1L
                val expected = JSONObject().put("kind", "grant").put("epoch", local.enrollment.epoch)
                    .put("grantId", grant.getString("grantId")).put("from", "desktop").put("to", "phone")
                    .put("fromRevision", auth.revision).put("revision", expectedRev)
                    .put("cursor", cursor).put("head", head)
                check(grant.getLong("revision") == expectedRev && grant.getLong("cursor") == cursor && grant.getString("head") == head) {
                    "Stale handover grant from desktop."
                }
                verifyDesktopSignature(auth.desktopPub, expected, grant.getString("signature"))
                db.execSQL("UPDATE authority_state SET holder='phone',revision=?,grant_id=?,pending_target='',handover_grant='' WHERE id=1",
                    arrayOf<Any>(expectedRev, grant.getString("grantId")))
                auth = authorityState(db)
            }
        }
        reply.optJSONObject("handoverReady")?.let { offer ->
            if (offer.optString("recipient") == "desktop" && auth.holder == "phone"
                && !reply.optBoolean("hasMoreEvents", false) && cursor == desktopCursor && head == desktopHead
                && waitingAndroidUploads(db) == 0L) {
                val expectedRev = auth.revision + 1L
                val expectedOffer = JSONObject().put("kind", "ready").put("epoch", local.enrollment.epoch)
                    .put("grantId", offer.getString("grantId")).put("sender", "phone").put("recipient", "desktop")
                    .put("fromRevision", auth.revision).put("revision", expectedRev)
                    .put("cursor", cursor).put("head", head)
                check(offer.getLong("revision") == expectedRev && offer.getLong("cursor") == cursor && offer.getString("head") == head) {
                    "Synchronize records before returning billing to Windows."
                }
                verifyDesktopSignature(auth.desktopPub, expectedOffer, offer.getString("signature"))
                val grantBody = JSONObject().put("kind", "grant").put("epoch", local.enrollment.epoch)
                    .put("grantId", offer.getString("grantId")).put("from", "phone").put("to", "desktop")
                    .put("fromRevision", auth.revision).put("revision", expectedRev)
                    .put("cursor", cursor).put("head", head)
                val sig = keys.sign(canonicalJson(grantBody).toByteArray(Charsets.UTF_8))
                val fullGrant = JSONObject(grantBody.toString()).put("signature", sig).toString()
                db.execSQL("UPDATE authority_state SET holder='desktop',revision=?,grant_id=?,pending_target='',handover_grant=? WHERE id=1",
                    arrayOf<Any>(expectedRev, offer.getString("grantId"), fullGrant))
                needsAnotherRound = true
            }
        }

        reply.optJSONObject("updateRecovery")?.let { proof ->
            check(proof.getLong("cursor") == cursor && at(db, cursor) == proof.getString("head"))
            writeValue(db, "update-recovery", proof.toString())
        }
        val catalog = reply.getJSONObject("catalog")
        val revision = catalog.getLong("revision")
        check(revision >= local.catalogue && catalog.getString("product") == "Example product $revision"
            && catalog.getString("customer") == "Example customer $revision") { "Unsafe catalog revision." }
        if (acked == cursor && !reply.optBoolean("hasMoreEvents", false)) {
            val reading = trustedReading(reply, local)
            db.execSQL("""UPDATE authority SET ack=?,catalogue=?,host=?,port=?,utc=?,uptime=?,boot=? WHERE id=1""",
                arrayOf<Any>(acked, revision, endpoint.host, endpoint.port, reading.utc, reading.uptime, reading.boot))
            writeValue(db, "last-authenticated-sync", Instant.ofEpochMilli(reading.utc).toString())
            !needsAnotherRound
        } else {
            db.execSQL("UPDATE authority SET ack=?,catalogue=? WHERE id=1", arrayOf<Any>(acked, revision))
            false
        }
    }

    fun requireUpdateRecovery() {
        val db = readableDatabase
        val local = state(db)
        if(BuildConfig.EDITION_ID == "public" && (local == null || (!local.enrollment.ready && local.enrollment.endpoint.pin.isEmpty()))) {
            val receipts = db.rawQuery("SELECT COUNT(*) FROM invoices", null).use { it.moveToFirst(); it.getLong(0) }
            val outstanding = db.rawQuery("SELECT COUNT(*) FROM local_intent", null).use { it.moveToFirst(); it.getLong(0) }
            check(!productionMode) { "Use the separately approved production deployment update procedure." }
            val drafts = db.rawQuery("SELECT count(*) FROM mobile_billing WHERE $meaningfulDraft", null).use { it.moveToFirst(); it.getLong(0) }
            val catalog = db.rawQuery("SELECT count(*) FROM mobile_catalog", null).use { it.moveToFirst(); it.getLong(0) }
            if (receipts != 0L || outstanding != 0L || drafts != 0L || catalog != 0L || saved(db, "business-profile") != null) {
                val proof = saved(db, "portable-update-recovery")?.let(::JSONObject)
                check(local != null && standaloneAuthority(db, local) && proof != null &&
                    proof.optString("stateHash") == portableStateHash(db) &&
                    (Instant.now().epochSecond - Instant.parse(proof.getString("checked")).epochSecond) in 0..600) {
                    "Save and verify a current recovery copy in Documents and Storage before installing an update."
                }
            }
            if(local != null) validateFence(db, local)
            check(db.rawQuery("PRAGMA quick_check", null).use { it.moveToFirst(); it.getString(0) } == "ok") {
                "The local billing database requires recovery before installing an update."
            }
            return
        }
        val state = requireState(db)
        val (cursor, head) = validateFence(db, state)
        val proof = saved(db, "update-recovery")?.let(::JSONObject)
        val missing = db.rawQuery("""SELECT COUNT(*) FROM invoices i LEFT JOIN mobile_archive a ON a.id=i.id
            WHERE json_extract(i.record,'$.billing')=2 AND a.id IS NULL""", null).use { it.moveToFirst(); it.getLong(0) }
        check(cursor == state.ack && missing == 0L && proof != null &&
            proof.getLong("cursor") == cursor && proof.getString("head") == head &&
            (Instant.now().epochSecond - Instant.parse(proof.getString("checked")).epochSecond) in 0..120) {
            "Waiting for Windows to verify a recovery backup of all invoices and original PDFs. Leave both apps open and retry."
        }
    }

    fun issue(id: String, requested: String?, source: String, bill: BillRules.Invoice? = null): JSONObject = write { db ->
        check(UUID.fromString(id).toString() == id && source in setOf("desktop", "phone")) { "Invalid request." }
        val local = requireState(db)
        val (cursor, digest) = validateFence(db, local)
        db.rawQuery("SELECT source,day,record FROM invoices WHERE id=?", arrayOf(id)).use { row ->
            if (row.moveToFirst()) {
                check(row.getString(0) == source && (requested == null || row.getString(1) == requested)) {
                    "A different request already used this ID."
                }
                val original = JSONObject(row.getString(2))
                val originalDraft = original.optJSONObject("draft")
                check(if (bill == null) originalDraft == null else originalDraft?.toString() == bill.draft.toString()) {
                    "A different invoice already used this request ID."
                }
                if (source == "phone" && bill != null) retireCommittedDraft(db, id)
                return@write original
            }
        }
        if (bill != null) {
            check(saved(db, "billing") == "2") {
                if (BuildConfig.EDITION_ID == "public") "Complete standalone setup or pair with COUNTER-037 Desktop to enable billing."
                else "Connect to the authorized desktop to enable billing."
            }
            if (BuildConfig.EDITION_ID == "public" && source == "phone" && saved(db, "business-profile") == null) {
                error("Complete your Business Profile before issuing invoices.")
            }
        }
        val auth = authorityState(db)
        check(local.enrollment.ready || (allowStandalone &&
            local.enrollment.endpoint.pin.isEmpty() && saved(db, "standalone-mode") == "1")) {
            "Finish the pending trusted enrollment before issuing invoices."
        }
        check(source != "phone" || auth.holder == "phone") {
            "Windows holds active billing authority. Save a draft or return billing to this phone while connected."
        }
        check(!hasConflicts(db)) { "Conflicting financial history requires review before issuing." }
        val clock = readClock()
        requireRunningClock(db, local, clock)
        val day = clock.day()
        check(day.year in 2000..2099 && (requested == null || requested == day.toString())) {
            "Use the current Asia/Kolkata business date."
        }
        val year = fiscalYear(day)
        val numCfg = activeNumbering(db, year)
        productionScope?.let { scope ->
            check((standaloneAuthority(db, local) || local.enrollment.ready) && productionActive(db)) {
                "Complete reviewed production activation before issuing."
            }
            check(year >= scope.firstYear && (cursor > 0L || year == scope.firstYear)) {
                "Reconcile the approved starting financial year before first production issuance."
            }
            scope.checkBill(checkNotNull(bill) { "Production invoices require financial details." })
        }
        val ordinal = next(db, local, year)
        db.execSQL("""INSERT INTO fiscal VALUES(?,?) ON CONFLICT(year) DO UPDATE SET next_ordinal=excluded.next_ordinal""",
            arrayOf<Any>(year, ordinal + 1L))
        val receipt = JSONObject().put("cursor", cursor + 1).put("id", id)
            .put("previous", digest).put("year", year).put("number", formatInvoiceNumber(ordinal, numCfg)).put("ordinal", ordinal)
            .put("date", day.toString()).put("issuedAt", Instant.ofEpochMilli(clock.utc).toString())
            .put("source", source).put("synthetic", !productionMode).put("grossPaise", 11800).put("taxPaise", 1800)
            .put("product", "Example product " + local.catalogue).put("customer", "Example customer " + local.catalogue)
        if (bill != null) {
            receipt.put("billing", 2).put("draft", bill.draft).put("profile", bill.profile).put("profileRevision", bill.profileRevision)
                .put("calculationVersion", BillRules.ENGINE).put("templateVersion", if (productionMode) BillRules.PRODUCTION_TEMPLATE else BillRules.TEMPLATE)
                .put("result", bill.result).put("words", bill.words)
                .put("grossPaise", bill.result.getJSONObject("totals").getString("gross"))
                .put("taxPaise", bill.result.getJSONObject("totals").getString("tax"))
                .put("customer", bill.draft.getJSONObject("party").getString("name"))
                .put("product", bill.draft.getJSONArray("items").getJSONObject(0).getString("description"))
        }
        if (bill != null && source == "phone") receipt.put("originalSource", "android-v1")
        val raw = receipt.toString()
        val head = hash(raw.toByteArray(Charsets.UTF_8))
        db.execSQL("INSERT INTO invoices VALUES(?,?,?,?,?,?,?,?)",
            arrayOf<Any>(cursor + 1, id, year, ordinal, source, day.toString(), head, raw))
        if (source == "phone" && bill != null) retireCommittedDraft(db, id)
        val fence = UUID.randomUUID().toString()
        keys.createFence(fence)
        val tag = keys.tag(fence, local.enrollment.epoch, cursor + 1L, head)
        db.execSQL("UPDATE authority SET fence=?,tag=?,utc=?,uptime=?,boot=? WHERE id=1",
            arrayOf<Any>(fence, tag, clock.utc, clock.uptime, clock.boot))
        // If the app dies after retiring the previous key and before SQLite commits, issuance stays locked.
        keys.removeFence(local.fence)
        receipt
    }

    fun documentReceipt(id: String): JSONObject {
        require(UUID.fromString(id).toString() == id)
        return readableDatabase.rawQuery("SELECT record FROM invoices WHERE id=?", arrayOf(id)).use { rows ->
            check(rows.moveToFirst()) { "The original requires a committed invoice." }
            JSONObject(rows.getString(0))
        }
    }

    fun boundOriginal(id: String): String? = checkedBinding(saved(readableDatabase, "original:" + id), id)

    fun bindOriginal(id: String, digest: String) = write { db ->
        val prior = checkedBinding(saved(db, "original:" + id), id)
        check(prior == null || prior == digest) { "The published original differs. Preserve it for recovery." }
        if (prior == null) {
            val proof = JSONObject().put("sha256", digest).put("signature", sign(documentBinding(id, digest)))
            writeValue(db, "original:" + id, proof.toString())
        }
    }

    private fun documentBinding(id: String, digest: String): ByteArray =
        ("counter-original-v1\n" + id + "\n" + BillRules.TEMPLATE + "\n" + digest).toByteArray(Charsets.US_ASCII)

    private fun checkedBinding(raw: String?, id: String): String? {
        if (raw == null) return null
        val proof = JSONObject(raw)
        val digest = proof.getString("sha256")
        val key = java.security.KeyFactory.getInstance("EC").generatePublic(
            java.security.spec.X509EncodedKeySpec(android.util.Base64.decode(publicKey(), android.util.Base64.DEFAULT))
        )
        val verifier = java.security.Signature.getInstance("SHA256withECDSA")
        verifier.initVerify(key)
        verifier.update(documentBinding(id, digest))
        check(verifier.verify(android.util.Base64.decode(proof.getString("signature"), android.util.Base64.DEFAULT))) {
            "The original PDF proof failed authentication. Preserve the file for recovery."
        }
        return digest
    }

    fun readableCustomerNames(): Boolean = (saved(readableDatabase, "readable-customer-names") ?: "1") == "1"

    fun status(): JSONObject {
        val db = readableDatabase
        val local = state(db)
        val clock = readClock()
        val year = fiscalYear(clock.day())
        val status = JSONObject().put("paired", local?.enrollment?.ready == true)
            .put("year", "$year–" + (year + 1).toString().takeLast(2))
        status.put("day", clock.day().toString())
            .put("billing", saved(db, "billing") == "2")
            .put("appearance", saved(db, "appearance") ?: "system")
            .put("readableCustomerNames", (saved(db, "readable-customer-names") ?: "1") == "1")
            .put("draft", currentDraft())
            .put("retiredDraft", saved(db, "retired-draft") ?: "")
            .put("profile", activeProfile(db))
            .put("profileRevision", profileRevision(db))
            .put("libraryPending", (saved(db, "library-cursor") ?: "0") != (saved(db, "library-head") ?: "0"))
        val conflicts = JSONArray()
        db.rawQuery("SELECT value FROM mobile_billing WHERE key LIKE 'catalog-conflict:%' ORDER BY rowid DESC LIMIT 50", null)
            .use { rows -> while (rows.moveToNext()) conflicts.put(JSONObject(rows.getString(0))) }
        status.put("catalogConflicts", conflicts)
        saved(db, "last-authenticated-sync")?.let { status.put("lastSync", it) }
        status.put("savedDraftCount", db.rawQuery("SELECT count(*) FROM mobile_billing WHERE $meaningfulDraft", null)
            .use { it.moveToFirst(); it.getInt(0) })
        status.put("catalogPending", db.rawQuery("SELECT count(*) FROM mobile_billing WHERE key LIKE 'catalog-queue:%'", null)
            .use { it.moveToFirst(); it.getInt(0) })
        db.rawQuery("""SELECT count(*),coalesce(sum(CAST(json_extract(record,'$.grossPaise') AS INTEGER)),0)
            FROM invoices WHERE json_extract(record,'$.billing')=2 AND day=?""",
            arrayOf(clock.day().toString())).use {
            it.moveToFirst()
            status.put("todayCount", it.getLong(0)).put("todayGross", it.getLong(1).toString())
        }
        val intent = db.rawQuery("""SELECT invoices.id,local_intent.day FROM local_intent
            LEFT JOIN invoices ON invoices.id=local_intent.uuid""", null).use { row ->
            when {
                !row.moveToFirst() -> "new"
                !row.isNull(0) -> "committed"
                row.getString(1) != clock.day().toString() -> "expired"
                else -> "pending"
            }
        }
        status.put("intent", intent)
        val numCfg = activeNumbering(db, year)
        val lastYearOrd = lastOrdinalForYear(db, year)
        val numSummary = JSONObject().put("year", year).put("label", fyLabel(year))
            .put("revision", numCfg.optInt("revision", 1))
            .put("config", numCfg)
            .put("locked", lastYearOrd > 0L)
            .put("lastIssuedOrdinal", lastYearOrd)
            .put("lastIssued", if (lastYearOrd > 0L) formatInvoiceNumber(lastYearOrd, numCfg) else JSONObject.NULL)
        status.put("numbering", numSummary)
        val auth = if (local != null) authorityState(db) else null
        val conflictCount = db.rawQuery("SELECT COUNT(*) FROM mobile_conflicts", null).use { if (it.moveToFirst()) it.getInt(0) else 0 }
        val isStandalone = local != null && standaloneAuthority(db, local)
        status.put("confirmDateRequired", isStandalone && local != null && local.reading.boot >= 0 &&
            clock.boot > local.reading.boot && clock.utc >= local.reading.utc)
        val profileConfigured = (!productionMode && BuildConfig.EDITION_ID != "public") || saved(db, "business-profile") != null
        status.put("edition", BuildConfig.EDITION_ID)
            .put("production", productionMode)
            .put("productionApprovalStatus", if (!productionMode) "candidate" else if (!profileConfigured) "setup" else if (productionActive(db)) "active" else "activation-required")
            .put("approvedStartingNumber", productionScope?.firstNumber ?: JSONObject.NULL)
            .put("standalone", isStandalone)
            .put("setupRequired", allowStandalone && (local == null ||
                (local.enrollment.endpoint.pin.isEmpty() && saved(db, "public-setup-unenrolled") == "1")))
            .put("profileConfigured", profileConfigured)
            .put("allowStandaloneProfile", allowStandalone)
        status.put("authorityHolder", auth?.holder ?: "desktop")
            .put("authorityLabel", if (isStandalone) "Phone (Standalone)" else if (auth?.holder == "desktop") "Windows" else "Phone")
            .put("authorityRevision", auth?.revision ?: 0L)
            .put("pendingTarget", auth?.pendingTarget ?: "")
            .put("conflictCount", conflictCount)
        if (local == null) return status.put("ready", false).put("reason",
            if (productionMode) "Complete the approved standalone business setup."
            else if (BuildConfig.EDITION_ID == "public") "Choose standalone billing or pair with Desktop Link."
            else "Pair with the authorized desktop.")
        var cursor = 0L
        try {
            cursor = validateFence(db, local).first
            requireRunningClock(db, local, clock)
            val nextOrd = next(db, local, year)
            val nextFormatted = formatInvoiceNumber(nextOrd, numCfg)
            numSummary.put("next", nextFormatted).put("nextOrdinal", nextOrd)
            status.put("next", nextFormatted)
            if (conflictCount > 0) {
                status.put("ready", false).put("reason", "Conflicting financial history requires review.")
            } else if (!local.enrollment.ready && !isStandalone) {
                status.put("ready", false).put("reason", "Finish the pending trusted enrollment before issuing invoices.")
            } else if (!profileConfigured) {
                status.put("ready", false).put("reason", "Complete your Business Profile before issuing invoices.")
            } else if (productionMode && !productionActive(db)) {
                status.put("ready", false).put("reason", "Complete reviewed production activation before issuing.")
            } else if (auth?.holder != "phone") {
                status.put("ready", false).put("reason", "Windows holds active billing authority. Save drafts offline or switch billing to this phone while connected.")
            } else {
                status.put("ready", true)
            }
        } catch (blocked: IllegalStateException) {
            status.put("ready", false).put("recoveryRestriction", !status.optBoolean("confirmDateRequired")).put("reason", blocked.message ?: "Authority is locked.")
        }
        if (saved(db, "billing") != "2" && status.optBoolean("ready")) {
            status.put("ready", false).put("reason",
                if (BuildConfig.EDITION_ID == "public") "Complete standalone setup or pair with Desktop Link to enable billing."
                else "Connect to the authorized desktop to enable billing.")
        }
        val recent = invoiceRows(db, "WHERE json_extract(record,'$.billing')=2 ORDER BY cursor DESC LIMIT 4", emptyArray())
        val archived = JSONObject()
        for (index in 0 until recent.length()) {
            val row = recent.getJSONObject(index)
            archived.put(row.getString("id"), row.getString("documentStatus"))
        }
        val waitingOriginals = db.rawQuery("""SELECT count(*) FROM invoices i LEFT JOIN mobile_archive a ON a.id=i.id
            WHERE i.cursor<=? AND a.id IS NULL AND json_extract(i.record,'$.billing')=2""", arrayOf(local.ack.toString()))
            .use { it.moveToFirst(); it.getLong(0) }
        return status.put("archived", archived).put("pending", maxOf(0L, cursor - local.ack) + waitingOriginals)
            .put("recent", recent).put("catalogue", local.catalogue)
    }

    private fun documentStatus(db: SQLiteDatabase, row: JSONObject): String {
        val id = row.getString("id")
        if (Originals(context, productionMode).present(id)) return "cached"
        if (row.optString("originalSource") == "android-v1") return "retry"
        return if (db.rawQuery("SELECT 1 FROM mobile_archive WHERE id=?", arrayOf(id)).use { it.moveToFirst() }) "ready" else "pending"
    }

    private fun invoiceRows(db: SQLiteDatabase, clause: String, args: Array<String>): JSONArray {
        val rows = JSONArray()
        db.rawQuery("SELECT record FROM invoices " + clause, args).use {
            while (it.moveToNext()) {
                val row = JSONObject(it.getString(0))
                row.put("documentStatus", documentStatus(db,row))
                rows.put(row)
            }
        }
        return rows
    }

    fun resolveCatalogConflict(op: String, revision: String, keepPhone: Boolean) = write { db ->
        require(UUID.fromString(op).toString() == op)
        check(state(db)?.enrollment?.ready == true) { "Connect to the enrolled desktop." }
        val conflict = JSONObject(checkNotNull(saved(db, "catalog-conflict:$op")))
        check(!conflict.optBoolean("resolutionPending")) { "A resolution is already awaiting synchronization." }
        val kind = conflict.getString("kind")
        val id = conflict.getString("id")
        val current = db.rawQuery("SELECT body FROM mobile_catalog WHERE kind=? AND id=? AND pending=0",
            arrayOf(kind, id)).use { if (it.moveToFirst()) JSONObject(it.getString(0)) else null }
        check(current != null && current.optString("revision") == revision) {
            "The desktop record changed again. Review the latest values."
        }
        // Retain the original decision and payload for local recovery/audit.
        writeValue(db, "catalog-resolved:$op", JSONObject(conflict.toString())
            .put("choice", if (keepPhone) "phone" else "desktop").put("reviewedRevision", revision).toString())
        if (!keepPhone) {
            db.execSQL("DELETE FROM mobile_billing WHERE key=?", arrayOf("catalog-conflict:$op"))
            return@write
        }
        val replacement = UUID.randomUUID().toString()
        val change = JSONObject(conflict.toString())
        change.remove("error")
        change.remove("resolutionPending")
        change.put("op", replacement).put("revision", revision)
        writeValue(db, "catalog-resolution:$replacement", op)
        writeValue(db, "catalog-queue:$replacement", change.toString())
        writeValue(db, "catalog-conflict:$op", conflict.put("resolutionPending", true).toString())
    }

    fun catalogRecord(kind: String, id: String): String {
        require(kind in setOf("products","customers"))
        return readableDatabase.rawQuery("SELECT body FROM mobile_catalog WHERE kind=? AND id=? AND pending=0",
            arrayOf(kind,id)).use { if (it.moveToFirst()) it.getString(0) else "null" }
    }

    fun page(kind: String, query: String, offset: Int, year: Int?, month: String?): JSONObject {
        require(offset >= 0 && query.length <= 240)
        val db = readableDatabase
        val search = query.trim().lowercase(java.util.Locale.ROOT)
        val limit = 25
        if (kind == "drafts") return draftPage(db, offset)
        if (kind == "invoices") {
            val clauses = mutableListOf("json_extract(record,'$.billing')=2")
            val args = mutableListOf<String>()
            if (year != null) { clauses.add("year=?"); args.add(year.toString()) }
            if (!month.isNullOrEmpty()) {
                require(Regex("[0-9]{4}-[0-9]{2}").matches(month))
                clauses.add("day>=? AND day<?")
                args.add(month + "-01")
                args.add(java.time.YearMonth.parse(month).plusMonths(1).toString() + "-01")
            }
            if (search.isNotEmpty()) {
                clauses.add("instr(lower(coalesce(json_extract(record,'$.customer'),'') || ' ' || json_extract(record,'$.number') || ' ' || day),?)>0")
                args.add(search)
            }
            args.add((limit + 1).toString()); args.add(offset.toString())
            val rows = invoiceRows(db, "WHERE " + clauses.joinToString(" AND ") + " ORDER BY cursor DESC LIMIT ? OFFSET ?", args.toTypedArray())
            val years = JSONArray()
            db.rawQuery("SELECT DISTINCT year FROM invoices WHERE json_extract(record,'$.billing')=2 ORDER BY year DESC", null)
                .use { while (it.moveToNext()) years.put(it.getInt(0)) }
            val months = JSONArray()
            db.rawQuery("SELECT DISTINCT substr(day,1,7) FROM invoices WHERE json_extract(record,'$.billing')=2" +
                (if (year != null) " AND year=?" else "") + " ORDER BY 1 DESC", if (year != null) arrayOf(year.toString()) else null)
                .use { while (it.moveToNext()) months.put(it.getString(0)) }
            val more = rows.length() > limit
            if (more) rows.remove(limit)
            return JSONObject().put("rows",rows).put("more",more).put("years",years).put("months",months)
        }
        require(kind in setOf("products","customers"))
        val rows = JSONArray()
        val filter = when (month) {
            "archived" -> " AND coalesce(json_extract(body,'$.archived'),0)=1"
            "all" -> ""
            else -> " AND coalesce(json_extract(body,'$.archived'),0)=0"
        }
        db.rawQuery("SELECT body FROM mobile_catalog WHERE kind=? AND instr(search,?)>0$filter ORDER BY sort,id LIMIT ? OFFSET ?",
            arrayOf(kind,search,(limit+1).toString(),offset.toString())).use {
            while (it.moveToNext()) rows.put(JSONObject(it.getString(0)))
        }
        val more = rows.length() > limit
        if (more) rows.remove(limit)
        return JSONObject().put("rows", rows).put("more", more)
    }

    private fun trustedReading(reply: JSONObject, local: State): Reading {
        val clock = readClock()
        val witness = Instant.parse(reply.getString("utc")).toEpochMilli()
        check(clock.boot >= 0 && clock.utc >= local.reading.utc && abs(clock.utc - witness) <= 30_000) {
            "Check the date and time with the trusted desktop before issuing."
        }
        return clock
    }

    private fun standaloneAuthority(db: SQLiteDatabase, local: State): Boolean {
        if (!allowStandalone || local.enrollment.ready ||
            local.enrollment.endpoint.pin.isNotEmpty() || saved(db, "standalone-mode") != "1") return false
        val authority = authorityState(db)
        return authority.holder == "phone" && authority.grantId == "android-standalone" &&
            authority.pendingTarget.isEmpty()
    }

    fun confirmStandaloneClock(expectedDate: String) = write { db ->
        val local = requireState(db)
        check(standaloneAuthority(db, local)) { "Only standalone billing can confirm its local date." }
        validateFence(db, local)
        check(!hasConflicts(db)) { "Preserve conflicting financial records for recovery." }
        val current = readClock()
        val prior = local.reading
        check(prior.boot >= 0 && current.boot > prior.boot && current.utc >= prior.utc &&
            current.day().toString() == expectedDate && current.day().year in 2000..2099) {
            "The device date or restart checkpoint could not be verified."
        }
        val latest = db.rawQuery("SELECT day FROM invoices ORDER BY cursor DESC LIMIT 1", null)
            .use { if (it.moveToFirst()) it.getString(0) else null }
        check(latest == null || expectedDate >= latest) { "The date precedes the latest committed invoice." }
        db.execSQL("UPDATE authority SET utc=?,uptime=?,boot=? WHERE id=1",
            arrayOf<Any>(current.utc, current.uptime, current.boot))
    }

    private fun requireRunningClock(db: SQLiteDatabase, local: State, current: Reading) {
        val standalone = standaloneAuthority(db, local)
        check(local.enrollment.ready || standalone) { "Finish enrollment with the authorized desktop." }
        val prior = local.reading
        check(prior.boot >= 0 && prior.boot == current.boot) {
            if (standalone) "Confirm the current business date after restarting the phone."
            else "Reconnect to the trusted desktop after restarting the phone."
        }
        val elapsed = current.uptime - prior.uptime
        val wall = current.utc - prior.utc
        check(elapsed >= 0 && wall >= 0 && abs(wall - elapsed) <= 2_000) {
            if (standalone) "The phone clock changed. Preserve the ledger and verify the device date."
            else "The phone clock changed. Reconnect to the trusted desktop before issuing."
        }
    }

    private fun next(db: SQLiteDatabase, local: State, year: Int): Long {
        val newest = db.rawQuery("SELECT year,ordinal FROM invoices ORDER BY cursor DESC LIMIT 1", null)
            .use { row -> if (row.moveToFirst()) row.getInt(0) to row.getLong(1) else null }
        check(newest == null || year >= newest.first) { "This financial year is already closed." }
        val expected = when {
            newest == null -> local.seed
            newest.first == year -> newest.second + 1
            else -> 1L
        }
        val sequence = db.rawQuery("SELECT next_ordinal FROM fiscal WHERE year=?", arrayOf(year.toString()))
            .use { row -> if (row.moveToFirst()) row.getLong(0) else null }
        check(if (newest != null && newest.first == year) sequence == expected else sequence == null) {
            "The fiscal counter does not match the committed ledger. Explicit recovery is required."
        }
        val configuredStart = activeNumbering(db, year).optLong("initial", 1L)
        return maxOf(expected, configuredStart)
    }

    private fun validateFence(db: SQLiteDatabase, local: State): Pair<Long, String> {
        check(!keys.isQuarantined()) { "The desktop rejected the history. Preserve records for explicit recovery." }
        val head = db.rawQuery("SELECT cursor,digest,record,year,ordinal FROM invoices ORDER BY cursor DESC LIMIT 1", null)
            .use { row ->
                if (!row.moveToFirst()) return@use 0L to ZERO
                val cursor = row.getLong(0)
                val digest = row.getString(1)
                val raw = row.getString(2)
                val record = JSONObject(raw)
                check(hash(raw.toByteArray(Charsets.UTF_8)) == digest && record.getLong("cursor") == cursor
                    && record.getInt("year") == row.getInt(3) && record.getLong("ordinal") == row.getLong(4)) {
                    "The last receipt does not match the protected checkpoint."
                }
                cursor to digest
            }
        val epoch = local.enrollment.epoch
        check(keys.fences() == setOf(local.fence) && MessageDigest.isEqual(
            local.tag.toByteArray(), keys.tag(local.fence, epoch, head.first, head.second).toByteArray(),
        )) { "Authority checkpoint mismatch. Preserve records and arrange explicit recovery." }
        return head
    }

    private fun at(db: SQLiteDatabase, cursor: Long): String {
        if (cursor == 0L) return ZERO
        return db.rawQuery("SELECT digest FROM invoices WHERE cursor=?", arrayOf(cursor.toString())).use { row ->
            check(row.moveToFirst()) { "Local checkpoint is missing." }
            row.getString(0)
        }
    }

    private fun requireState(db: SQLiteDatabase): State = state(db) ?: error("Enroll with the authorized desktop.")

    private inline fun <T> write(action: (SQLiteDatabase) -> T): T {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val result = action(db)
            db.setTransactionSuccessful()
            return result
        } finally {
            db.endTransaction()
        }
    }
}
