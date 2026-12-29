package com.counter.mobile.pilot

import java.net.URI
import java.security.MessageDigest
import javax.net.ssl.HttpsURLConnection
import org.json.JSONObject

/** Public metadata and downloads are restricted to the official repository. */
internal object PublicGitHub {
    private const val REPO = "saileshchikkam/COUNTER-037"
    private const val API = "https://api.github.com/repos/$REPO/releases/latest"
    const val PAGE = "https://github.com/$REPO/releases"
    private const val MANIFEST = "COUNTER-037-release.json"
    private val allowedHosts = setOf("api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")
    data class Asset(val file: String, val bytes: Long, val hash: String, val url: String)
    data class Release(val version: String, val notes: String, val apk: Asset, val manifest: Asset?)

    private fun allowed(uri: URI): Boolean = uri.scheme == "https" && uri.host in allowedHosts &&
        uri.port in listOf(-1, 443) && uri.userInfo == null && uri.fragment == null

    fun open(url: String, accept: String, allowMissing: Boolean = false): HttpsURLConnection? {
        var target = URI(url)
        repeat(4) {
            check(allowed(target)) { "The public update redirected outside GitHub." }
            val connection = target.toURL().openConnection() as HttpsURLConnection
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 8_000
            connection.readTimeout = 12_000
            connection.setRequestProperty("User-Agent", "COUNTER-037")
            connection.setRequestProperty("Accept", accept)
            connection.setRequestProperty("Accept-Encoding", "identity")
            try {
                when (connection.responseCode) {
                    200 -> return connection
                    404 -> if (allowMissing) { connection.disconnect(); return null }
                    301, 302, 303, 307, 308 -> {
                        val location = checkNotNull(connection.getHeaderField("Location"))
                        target = target.resolve(location)
                        connection.disconnect()
                        return@repeat
                    }
                }
                error("The official release service is unavailable.")
            } catch (failure: Exception) {
                connection.disconnect()
                throw failure
            }
        }
        error("The public release redirected too many times.")
    }

    fun parse(release: JSONObject): Release {
        val tag = release.getString("tag_name")
        check(!release.getBoolean("draft") && !release.getBoolean("prerelease") &&
            Regex("v(?:0|[1-9][0-9]{0,4})\\.(?:0|[1-9][0-9]{0,4})\\.(?:0|[1-9][0-9]{0,4})").matches(tag)) {
            "No compatible stable public release was returned."
        }
        val version = tag.drop(1)
        val assets = release.getJSONArray("assets")
        check(assets.length() <= 40)
        fun asset(name: String, maximum: Long, optional: Boolean = false): Asset? {
            val matches = (0 until assets.length()).map { assets.getJSONObject(it) }.filter { it.getString("name") == name }
            if (optional && matches.isEmpty()) return null
            check(matches.size == 1) { "A public release asset is missing or ambiguous." }
            val row = matches.single()
            val url = "$PAGE/download/$tag/$name"
            val digest = row.optString("digest")
            val size = row.getLong("size")
            check(row.getString("browser_download_url") == url && size in 1..maximum &&
                Regex("sha256:[0-9a-f]{64}").matches(digest)) { "The public release asset could not be verified." }
            return Asset(name, size, digest.removePrefix("sha256:"), url)
        }
        return Release(version, release.optString("body").take(4096),
            checkNotNull(asset("COUNTER-037-$version.apk", 536_870_912L)), asset(MANIFEST, 65_536, true))
    }

    fun discover(): Release? {
        val connection = open(API, "application/vnd.github+json", true) ?: return null
        val raw = try { connection.inputStream.use { it.readNBytes(512 * 1024 + 1) } }
            finally { connection.disconnect() }
        check(raw.size <= 512 * 1024) { "Public release details exceed the size limit." }
        return parse(JSONObject(raw.toString(Charsets.UTF_8)))
    }

    fun readManifest(asset: Asset): ByteArray {
        val connection = checkNotNull(open(asset.url, "application/octet-stream"))
        val bytes = try { connection.inputStream.use { it.readNBytes(65_537) } }
            finally { connection.disconnect() }
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 255) }
        check(bytes.size.toLong() == asset.bytes && digest == asset.hash) { "Signed release information does not match GitHub." }
        return bytes
    }
}
