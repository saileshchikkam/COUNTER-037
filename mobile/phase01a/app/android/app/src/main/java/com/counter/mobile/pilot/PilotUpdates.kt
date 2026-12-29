package com.counter.mobile.pilot

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.File
import java.io.FileOutputStream
import java.net.URI
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.time.Instant
import java.util.Base64
import java.util.UUID
import javax.net.ssl.HttpsURLConnection
import org.json.JSONObject

internal class PilotUpdates(private val context: Context) {
    private val folder = File(context.filesDir, "verified-updates")
    private var release: JSONObject? = null
    private var downloaded: File? = null
    private var checked: Instant? = null
    @Volatile var progress = 0L
        private set

    private data class Config(val origin: String, val publicKey: ByteArray)
    private fun config(): Config {
        val raw = context.assets.open(BuildConfig.UPDATE_CONFIG_ASSET).use { it.readNBytes(4097) }
        check(raw.size <= 4096) { "The update configuration is invalid." }
        val json = JSONObject(raw.toString(Charsets.UTF_8))
        val uri = URI(if (BuildConfig.EDITION_ID == "public") "https://github.com" else json.getString("origin"))
        check(uri.scheme == "https" && uri.host != null && uri.userInfo == null &&
            uri.query == null && uri.fragment == null && uri.path in listOf("", "/")) {
            "The private update service configuration is invalid."
        }
        return Config(uri.toString().trimEnd('/'), Base64.getDecoder().decode(json.getString("publicKey")))
    }

    fun configured(): Boolean = BuildConfig.EDITION_ID == "public" || runCatching { config() }.isSuccess

    private fun open(config: Config, path: String, access: String): HttpsURLConnection {
        require(Regex("[A-Za-z0-9._~+/-]{16,2048}={0,2}").matches(access)) { "An authorized update session is required." }
        val connection = URI(config.origin + path).toURL().openConnection() as HttpsURLConnection
        connection.instanceFollowRedirects = false
        connection.connectTimeout = 8_000
        connection.readTimeout = 8_000
        connection.setRequestProperty("Authorization", "Bearer " + access)
        connection.setRequestProperty("Accept-Encoding", "identity")
        try {
            val status = connection.responseCode
            check(status == 200) {
                if (status == 401 || status == 403) "Update access has expired."
                else "The private update service is unavailable."
            }
            return connection
        } catch (failure: Exception) {
            connection.disconnect()
            throw failure
        }
    }

    private fun version(value: String): List<Int> {
        val parts = Regex("(0|[1-9][0-9]{0,4})\\.(0|[1-9][0-9]{0,4})\\.(0|[1-9][0-9]{0,4})(?:-(dev|rc([1-9][0-9]{0,4})))?")
            .matchEntire(value) ?: error("The release version is unsupported.")
        val rank = if (parts.groupValues[4].isEmpty()) 100_000 else parts.groupValues[5].toIntOrNull() ?: 0
        return parts.groupValues.drop(1).take(3).map(String::toInt) + rank
    }
    private fun compare(left: String, right: String): Int {
        return version(left).zip(version(right)).map { (a,b) -> a.compareTo(b) }.firstOrNull { it != 0 } ?: 0
    }

    private fun manifest(config: Config, access: String, discovered: PublicGitHub.Release? = null): JSONObject {
        val raw = if (discovered != null) PublicGitHub.readManifest(checkNotNull(discovered.manifest))
        else {
            val connection = open(config, "/pilot/releases/latest", access)
            try { connection.inputStream.use { it.readNBytes(65_537) } }
            finally { connection.disconnect() }
        }
        check(raw.size <= 65_536)
        val envelope = JSONObject(raw.toString(Charsets.UTF_8))
        check(envelope.keys().asSequence().toSet() == setOf("manifest", "signature"))
        val bytes = Base64.getDecoder().decode(envelope.getString("manifest"))
        val signature = Signature.getInstance("Ed25519")
        signature.initVerify(KeyFactory.getInstance("Ed25519").generatePublic(X509EncodedKeySpec(config.publicKey)))
        signature.update(bytes)
        check(signature.verify(Base64.getDecoder().decode(envelope.getString("signature")))) {
            "The update signature could not be verified."
        }
        val value = JSONObject(bytes.toString(Charsets.UTF_8))
        check(value.getInt("schema") == 1 && value.getString("product") == BuildConfig.UPDATE_PRODUCT &&
            value.getString("channel") == BuildConfig.UPDATE_CHANNEL) { "The update is for a different application or channel." }
        val id = value.getString("id")
        check(UUID.fromString(id).toString() == id && Regex("[a-f0-9]{40}").matches(value.getString("build")))
        val at = Instant.parse(value.getString("published"))
        val expires = Instant.parse(value.getString("expires"))
        val now = Instant.now()
        check(!at.isAfter(now.plusSeconds(300)) && expires.isAfter(now) && !expires.isAfter(at.plusSeconds(31*86400))) {
            "The release information has expired or is not yet valid."
        }
        val target = value.getString("version")
        val current = BuildConfig.VERSION_NAME
        check(compare(target, current) >= 0 && compare(value.getString("minimumVersion"), current) <= 0 &&
            2 in value.getInt("protocolMin")..value.getInt("protocolMax") && value.getString("notes").length <= 4096) {
            "The update cannot safely migrate this installation."
        }
        val apk = value.getJSONObject("packages").getJSONObject("android")
        check(Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,100}\\.apk").matches(apk.getString("file")) &&
            Regex("[a-f0-9]{64}").matches(apk.getString("sha256")) && apk.getLong("bytes") in 1..536_870_912L &&
            apk.getString("applicationId") == context.packageName && apk.getString("signerSha256") in installedSigners() &&
            apk.getLong("versionCode") >= BuildConfig.VERSION_CODE &&
            (target == current || apk.getLong("versionCode") > BuildConfig.VERSION_CODE) &&
            apk.getInt("minimumOs") in 1..Build.VERSION.SDK_INT && 4 in apk.getInt("schemaMin")..apk.getInt("schemaMax")) {
            "The Android package identity, version or compatibility is invalid."
        }
        if (discovered != null) check(target == discovered.version &&
            apk.getString("file") == discovered.apk.file && apk.getLong("bytes") == discovered.apk.bytes &&
            apk.getString("sha256") == discovered.apk.hash) {
            "The signed update does not match the published Android asset."
        }
        return value
    }

    private fun installedSigners(): Set<String> = signers(context.packageManager.getPackageInfo(context.packageName,
        PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES.toLong())).signingInfo)

    private fun signers(info: android.content.pm.SigningInfo?): Set<String> =
        info?.apkContentsSigners?.map { hex(MessageDigest.getInstance("SHA-256").digest(it.toByteArray())) }?.toSet().orEmpty()

    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it.toInt() and 255) }

    fun check(access: String, download: Boolean): JSONObject {
        downloaded = null
        val public = BuildConfig.EDITION_ID == "public"
        val discovered = if (public) PublicGitHub.discover() else null
        if (public && (discovered == null || compare(discovered.version, BuildConfig.VERSION_NAME) <= 0)) {
            release = null
            return JSONObject().put("state", "current").put("latest", BuildConfig.VERSION_NAME)
                .put("checked", Instant.now().toString()).put("bytes", 0).put("notes", "No newer stable public release is available.")
        }
        val config = runCatching { config() }.getOrNull()
        if (public && (config == null || discovered?.manifest == null)) {
            release = null
            return JSONObject().put("state", "manual").put("latest", discovered!!.version)
                .put("checked", Instant.now().toString()).put("bytes", discovered.apk.bytes)
                .put("notes", "Trusted update verification is unavailable. Review the official release page.")
        }
        checkNotNull(config) { "Restricted updates have not been configured on this phone." }
        val previous = release
        val latest = manifest(config, access, discovered)
        release = latest
        checked = Instant.now()
        val packageInfo = latest.getJSONObject("packages").getJSONObject("android")
        val result = JSONObject().put("latest", latest.getString("version")).put("checked", checked.toString())
            .put("bytes", packageInfo.getLong("bytes")).put("notes", latest.getString("notes"))
        if (latest.getString("version") == BuildConfig.VERSION_NAME) return result.put("state", "current")
        if (!download || previous?.toString() != latest.toString()) return result.put("state", "available")
        folder.mkdirs()
        check(folder.usableSpace >= packageInfo.getLong("bytes") + 128L * 1024 * 1024) {
            "Free storage before downloading the update."
        }
        val tmp = File.createTempFile(".pilot-", ".part", folder)
        try {
            val connection = if (discovered != null) checkNotNull(PublicGitHub.open(discovered.apk.url, "application/octet-stream"))
                else open(config, "/pilot/releases/" + latest.getString("id") + "/" + packageInfo.getString("file"), access)
            progress = 0
            try {
                connection.inputStream.use { stream ->
                    FileOutputStream(tmp).use { output ->
                        val buffer = ByteArray(256 * 1024)
                        while (true) {
                            val read = stream.read(buffer)
                            if (read < 0) break
                            progress += read
                            check(progress <= packageInfo.getLong("bytes")) { "The download size differs from the verified release." }
                            output.write(buffer, 0, read)
                        }
                        output.fd.sync()
                    }
                }
            } finally { connection.disconnect() }
            val target = File(folder, latest.getString("id") + ".apk")
            java.nio.file.Files.move(tmp.toPath(), target.toPath(), java.nio.file.StandardCopyOption.ATOMIC_MOVE,
                java.nio.file.StandardCopyOption.REPLACE_EXISTING)
            try { verifyApk(target, latest) } catch (failure: Exception) {
                target.delete()
                throw failure
            }
            downloaded = target
            return result.put("state", "ready").put("progress", progress)
        } finally { tmp.delete() }
    }

    private fun verifyApk(file: File, release: JSONObject) {
        val metadata = release.getJSONObject("packages").getJSONObject("android")
        check(file.isFile && file.length() == metadata.getLong("bytes")) { "The verified download is incomplete." }
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { stream ->
            val buffer = ByteArray(256 * 1024)
            while (true) {
                val read = stream.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
            }
        }
        check(hex(digest.digest()) == metadata.getString("sha256")) { "The downloaded update could not be verified." }
        val archive = context.packageManager.getPackageArchiveInfo(file.path,
            PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES.toLong()))
        check(archive != null && archive.packageName == context.packageName && archive.versionName == release.getString("version") &&
            archive.longVersionCode == metadata.getLong("versionCode") && archive.longVersionCode > BuildConfig.VERSION_CODE &&
            (archive.applicationInfo?.minSdkVersion ?: Int.MAX_VALUE) <= Build.VERSION.SDK_INT &&
            signers(archive.signingInfo) == installedSigners() && installedSigners().isNotEmpty()) {
            "The downloaded APK does not match the installed application and signer."
        }
    }

    fun install(activity: Activity) {
        val file = downloaded ?: error("Download and verify the update first.")
        val latest = release ?: error("Check for updates first.")
        val now = Instant.now()
        check(now.isBefore(Instant.parse(latest.getString("expires"))) &&
            checked?.plusSeconds(600)?.isAfter(now) == true) { "Check for updates again before installing." }
        verifyApk(file, latest)
        if (!context.packageManager.canRequestPackageInstalls()) {
            activity.runOnUiThread {
                activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + context.packageName)))
            }
            error("Allow this app as an install source in Android Settings, then return and tap Install again.")
        }
        val uri = FileProvider.getUriForFile(context, context.packageName + ".maintenance", file)
        activity.runOnUiThread {
            activity.startActivity(Intent(Intent.ACTION_INSTALL_PACKAGE, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
        }
    }
}
