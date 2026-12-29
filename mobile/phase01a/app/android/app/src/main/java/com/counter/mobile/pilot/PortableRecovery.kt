package com.counter.mobile.pilot

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import java.io.DataInputStream
import java.io.DataOutputStream
import java.nio.ByteBuffer
import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec
import org.json.JSONObject

/**
 * Encrypted portable standalone recovery copy. Inspection never installs the ledger
 * or imports an issuance grant. Android Keystore private keys stay on the device.
 */
internal fun portableStateHash(db: SQLiteDatabase): String {
    val digest = MessageDigest.getInstance("SHA-256")
    val queries = listOf(
        "SELECT * FROM authority ORDER BY id",
        "SELECT * FROM authority_state ORDER BY id",
        "SELECT * FROM fiscal ORDER BY year",
        "SELECT * FROM invoices ORDER BY cursor",
        "SELECT * FROM local_intent ORDER BY id",
        "SELECT * FROM retained_drafts ORDER BY uuid",
        "SELECT * FROM mobile_catalog ORDER BY kind,id",
        "SELECT * FROM mobile_archive ORDER BY id",
        "SELECT * FROM mobile_conflicts ORDER BY id",
        "SELECT key,value FROM mobile_billing WHERE key<>'portable-update-recovery' ORDER BY key",
    )
    for (query in queries) {
        digest.update(query.toByteArray(Charsets.UTF_8))
        db.rawQuery(query, null).use { rows ->
            while (rows.moveToNext()) {
                val values = org.json.JSONArray()
                for (i in 0 until rows.columnCount) values.put(if (rows.isNull(i)) JSONObject.NULL else rows.getString(i))
                digest.update(values.toString().toByteArray(Charsets.UTF_8))
                digest.update(0.toByte())
            }
        }
    }
    return com.counter.mobile.link.Probe.hex(digest.digest())
}

internal class PortableRecovery(private val context: Context) {
    private val magic = "COUNTER-RECOVERY-1".toByteArray(Charsets.US_ASCII)
    private val random = SecureRandom()
    private val originalPath = Regex("originals/[0-9a-f-]{36}\\.pdf")
    private val maxArchiveBytes = 512L * 1024 * 1024

    private fun temporary(): File = File(context.cacheDir, "counter-recovery-" + UUID.randomUUID()).apply {
        check(mkdir()) { "Could not prepare a private recovery workspace." }
    }

    private fun key(password: CharArray, salt: ByteArray): SecretKeySpec {
        require(password.size in 12..128) { "Use a recovery passphrase of at least 12 characters." }
        val spec = PBEKeySpec(password, salt, 600_000, 256)
        val bytes = try { SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded }
            finally { spec.clearPassword() }
        return try { SecretKeySpec(bytes, "AES") } finally { bytes.fill(0) }
    }

    private fun frameCipher(mode: Int, key: SecretKeySpec, salt: ByteArray, noncePrefix: ByteArray,
                            sequence: Int, length: Int): Cipher {
        val seq = ByteBuffer.allocate(4).putInt(sequence).array()
        val size = ByteBuffer.allocate(4).putInt(length).array()
        return Cipher.getInstance("AES/GCM/NoPadding").apply {
            init(mode, key, GCMParameterSpec(128, noncePrefix + seq))
            updateAAD(magic + salt + noncePrefix + seq + size)
        }
    }

    // Frame-sized authentication avoids loading a large recovery copy into memory.
    // The authenticated zero-length final frame detects truncation; frame indexes
    // and authenticated lengths prevent reorder, insertion and omission.
    private inner class EncryptedOutput(output: OutputStream, password: CharArray) : OutputStream() {
        private val stream = DataOutputStream(output)
        private val salt = ByteArray(16).also(random::nextBytes)
        private val noncePrefix = ByteArray(8).also(random::nextBytes)
        private val secret = key(password, salt)
        private val buffer = ByteArray(256 * 1024)
        private var buffered = 0
        private var sequence = 0
        private var closed = false
        init { stream.write(magic); stream.write(salt); stream.write(noncePrefix) }

        private fun frame(length: Int) {
            check(sequence >= 0)
            val encrypted = frameCipher(Cipher.ENCRYPT_MODE, secret, salt, noncePrefix, sequence++, length)
                .doFinal(buffer, 0, length)
            stream.writeInt(length)
            stream.write(encrypted)
            buffered = 0
        }
        override fun write(value: Int) = write(byteArrayOf(value.toByte()), 0, 1)
        override fun write(data: ByteArray, offset: Int, length: Int) {
            check(!closed)
            var position = offset
            var remaining = length
            while (remaining > 0) {
                val count = minOf(remaining, buffer.size - buffered)
                data.copyInto(buffer, buffered, position, position + count)
                buffered += count; position += count; remaining -= count
                if (buffered == buffer.size) frame(buffered)
            }
        }
        override fun close() {
            if (closed) return
            try {
                if (buffered > 0) frame(buffered)
                frame(0)
            } finally {
                closed = true
                buffer.fill(0)
                stream.close()
            }
        }
    }

    private fun decrypt(password: CharArray, input: InputStream, output: OutputStream) {
        DataInputStream(input).use { encrypted ->
            val marker = ByteArray(magic.size).also(encrypted::readFully)
            require(MessageDigest.isEqual(marker, magic)) { "This is not a COUNTER recovery copy." }
            val salt = ByteArray(16).also(encrypted::readFully)
            val noncePrefix = ByteArray(8).also(encrypted::readFully)
            val secret = key(password, salt)
            var sequence = 0
            var size = 0L
            while (true) {
                val length = encrypted.readInt()
                require(length in 0..256 * 1024 && sequence >= 0) { "Invalid recovery frame." }
                size += length
                require(size <= maxArchiveBytes + 16 * 1024 * 1024) { "Recovery copy exceeds the supported size." }
                val bytes = ByteArray(length + 16).also(encrypted::readFully)
                val plain = frameCipher(Cipher.DECRYPT_MODE, secret, salt, noncePrefix, sequence++, length)
                    .doFinal(bytes)
                if (length == 0) {
                    require(encrypted.read() == -1) { "Unexpected data after the recovery copy." }
                    return
                }
                check(plain.size == length)
                output.write(plain)
            }
        }
    }

    private fun digest(input: InputStream): String = input.use {
        val hash = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(64 * 1024)
        while (true) {
            val count = it.read(buffer)
            if (count < 0) break
            hash.update(buffer, 0, count)
        }
        com.counter.mobile.link.Probe.hex(hash.digest())
    }

    private fun manifest(files: Map<String, File>): JSONObject = JSONObject().apply {
        files.forEach { (name, file) ->
            put(name, JSONObject().put("bytes", file.length()).put("sha256", digest(file.inputStream())))
        }
    }

    fun write(ledger: PilotLedger, password: CharArray, output: OutputStream): JSONObject {
        val stage = temporary()
        try {
            val originals = Originals(context, ledger.productionMode)
            val files = linkedMapOf<String, File>()
            for (id in ledger.recoveryInvoices()) {
                val receipt = ledger.documentReceipt(id)
                val file = originals.local(receipt, ledger)
                check(ledger.boundOriginal(id) == digest(file.inputStream())) { "An original PDF requires recovery." }
                files["originals/$id.pdf"] = file
            }
            val database = File(stage, "ledger.sqlite3")
            ledger.recoverySnapshot(database)
            files["ledger.sqlite3"] = database
            check(files.values.sumOf { it.length() } <= maxArchiveBytes) {
                "This recovery copy exceeds the supported portable size. Preserve the existing application data."
            }
            val index = manifest(files)
            val metadata = JSONObject().put("format", 1).put("edition", BuildConfig.EDITION_ID)
                .put("mode", "standalone-inspection").put("environment", if (ledger.productionMode) "production" else "candidate").put("files", index)
            ZipOutputStream(EncryptedOutput(output, password)).use { zip ->
                for ((name, file) in files) {
                    zip.putNextEntry(ZipEntry(name))
                    file.inputStream().use { it.copyTo(zip) }
                    zip.closeEntry()
                }
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write(metadata.toString().toByteArray(Charsets.UTF_8))
                zip.closeEntry()
            }
            return summarize(database, files.keys, index, ledger.productionMode)
        } finally { stage.deleteRecursively() }
    }

    fun inspect(password: CharArray, input: InputStream): JSONObject {
        val stage = temporary()
        try {
            val packed = File(stage, "verified.zip")
            // Authenticate the complete framed archive before reading its entries.
            packed.outputStream().use { decrypt(password, input, it) }
            val files = linkedMapOf<String, File>()
            var total = 0L
            ZipInputStream(packed.inputStream()).use { zip ->
                while (true) {
                    val entry = zip.nextEntry ?: break
                    val name = entry.name
                    require(!entry.isDirectory && name !in files &&
                        (name == "ledger.sqlite3" || name == "manifest.json" || originalPath.matches(name))) {
                        "Recovery copy contains an unexpected entry."
                    }
                    val target = File(stage, name)
                    target.parentFile?.mkdirs()
                    target.outputStream().use { output ->
                        val block = ByteArray(64 * 1024)
                        while (true) {
                            val count = zip.read(block)
                            if (count < 0) break
                            total += count
                            require(total <= maxArchiveBytes + 16 * 1024 * 1024) { "Recovery copy exceeds the supported size." }
                            output.write(block, 0, count)
                        }
                    }
                    files[name] = target
                    zip.closeEntry()
                }
            }
            val metadata = JSONObject(checkNotNull(files.remove("manifest.json")).readText())
            require(metadata.getInt("format") == 1 && metadata.getString("edition") == BuildConfig.EDITION_ID &&
                metadata.getString("mode") == "standalone-inspection") { "This recovery copy belongs to a different edition or format." }
            val expected = metadata.getJSONObject("files")
            val actual = manifest(files)
            check(expected.keys().asSequence().toSet() == actual.keys().asSequence().toSet() &&
                files.keys.all { name ->
                    val stored = expected.getJSONObject(name)
                    val computed = actual.getJSONObject(name)
                    stored.getLong("bytes") == computed.getLong("bytes") &&
                        stored.getString("sha256") == computed.getString("sha256")
                }) { "Recovery copy checksum verification failed." }
            val environment = metadata.optString("environment", "candidate")
            require(environment in setOf("candidate", "production"))
            return summarize(checkNotNull(files["ledger.sqlite3"]), files.keys, expected, environment == "production")
        } finally { stage.deleteRecursively() }
    }

    private fun summarize(database: File, names: Set<String>, index: JSONObject, production: Boolean): JSONObject =
        SQLiteDatabase.openDatabase(database.absolutePath, null, SQLiteDatabase.OPEN_READONLY).use { db ->
            check(db.rawQuery("PRAGMA integrity_check", null).use { it.moveToFirst() && it.getString(0) == "ok" }) {
                "The recovery database failed its integrity check."
            }
            val storedEnvironment = db.rawQuery("SELECT value FROM mobile_billing WHERE key='billing-environment'", null)
                .use { if(it.moveToFirst()) it.getString(0) else "candidate" }
            check(storedEnvironment == (if (production) "production" else "candidate")) { "Recovery environment differs." }
            var cursor = 0L
            var previous = "0".repeat(64)
            var originals = 0
            val required = mutableSetOf<String>()
            db.rawQuery("SELECT cursor,id,digest,record FROM invoices ORDER BY cursor", null).use { rows ->
                while (rows.moveToNext()) {
                    val id = rows.getString(1)
                    val raw = rows.getString(3)
                    val receipt = JSONObject(raw)
                    val hash = digest(raw.byteInputStream(Charsets.UTF_8))
                    cursor++
                    check(rows.getLong(0) == cursor && receipt.getLong("cursor") == cursor &&
                        receipt.getString("id") == id && receipt.getString("previous") == previous &&
                        rows.getString(2) == hash && receipt.getBoolean("synthetic") == !production) { "Recovery ledger history differs." }
                    previous = hash
                    if (receipt.optInt("billing") == 2) {
                        val name = "originals/$id.pdf"
                        required.add(name)
                        val bound = db.rawQuery("SELECT value FROM mobile_billing WHERE key=?", arrayOf("original:$id"))
                            .use { check(it.moveToFirst()); JSONObject(it.getString(0)).getString("sha256") }
                        check(index.getJSONObject(name).getString("sha256") == bound) { "An original PDF differs from its ledger binding." }
                        originals++
                    }
                }
            }
            check(names == required + "ledger.sqlite3") { "Recovery copy contains missing or unexpected originals." }
            JSONObject().put("receipts", cursor).put("originals", originals).put("ledgerHash", previous)
                .put("stateHash", portableStateHash(db))
                .put("environment", if (production) "production" else "candidate").put("authorityRestored", false)
        }
}
