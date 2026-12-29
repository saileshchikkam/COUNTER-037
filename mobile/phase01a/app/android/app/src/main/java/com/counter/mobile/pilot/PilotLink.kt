package com.counter.mobile.pilot

import android.content.Context
import android.net.Uri
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.SystemClock
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import org.json.JSONObject
import java.io.IOException
import java.net.Proxy
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException
import java.net.URL
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

open internal class DesktopLinkIssue(message: String) : IOException(message)
internal class EnrollmentRejected : DesktopLinkIssue("The desktop rejected pairing. Check whether it already has a trusted device or the pairing code expired.")
internal class EnrollmentNotSent : DesktopLinkIssue("The desktop could not be reached before sending the pairing request. Check Desktop Link and try again.")
internal class DesktopUnavailable(message: String) : IOException(message)

internal class WitnessRejected : IOException("The desktop rejected the ledger checkpoint. Issuance is locked.")

internal class PilotLink(private val context: Context, private val ledger: PilotLedger) {
    private val discovery = context.getSystemService(NsdManager::class.java)
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    @Volatile private var wakeRevision: String? = null
    @Volatile private var moreWork = false
    @Volatile var authenticatedExchanges = 0L
        private set
    @Volatile private var desktopPublicKey: String? = null

    // This is a notification only. A signed exchange still verifies every receipt and next number.
    fun waitForChange(enrollment: Enrollment): Boolean {
        if(moreWork)return true
        val revision = wakeRevision ?: return false
        val nonce = UUID.randomUUID().toString()
        return try {
            val response = post(enrollment.endpoint, "/pilot/wake",
                JSONObject().put("epoch", enrollment.epoch).put("nonce",nonce).put("after",revision), 28_000)
            check(response.getString("nonce") == nonce)
            UUID.fromString(response.getString("revision"))
            true
        } catch (_: IOException) { false }
    }

    fun pair(data: String) {
        val wrongQr = "This is not a " + BuildConfig.BRAND_NAME + " QR code."
        require(data.length <= 300) { wrongQr }
        val uri = Uri.parse(data)
        val reconnect = uri.authority == "reconnect"
        val fields = if (reconnect) setOf("host", "port", "pin") else setOf("host", "port", "pin", "token")
        require(uri.scheme == BuildConfig.QR_SCHEME && (reconnect || uri.authority == "pair") && uri.path.isNullOrEmpty()
            && uri.fragment == null && uri.queryParameterNames == fields
            && uri.queryParameterNames.all { uri.getQueryParameters(it).size == 1 }) {
            wrongQr
        }
        val pin = uri.getQueryParameter("pin").orEmpty()
        val token = uri.getQueryParameter("token").orEmpty()
        require(HEX.matches(pin) && (reconnect || HEX.matches(token))) { "Invalid pairing code." }
        val endpoint = endpoint(uri.getQueryParameter("host").orEmpty(),
            uri.getQueryParameter("port")?.toIntOrNull() ?: 0, pin)
        val existing = ledger.enrollment()
        if (existing?.ready == true) {
            check(existing.endpoint.pin == pin) { "This QR belongs to a different desktop. Open Desktop Link on your original paired desktop." }
            sync(endpoint.host + ":" + endpoint.port)
            return
        }
        require(!reconnect) { "Scan a pairing QR from a desktop ready to enroll this phone." }
        val enrollment = ledger.beginEnrollment(endpoint)
        val body = JSONObject().put("epoch", enrollment.epoch).put("peer", ledger.publicKey())
            .put("token", token).put("authorityProtocol", 2).put("edition", BuildConfig.EDITION_ID)
            .put("mode", if (ledger.productionMode) "production" else "candidate")
        val reply = try {
            post(endpoint, "/pilot/enroll", body)
        } catch (rejected: DesktopLinkIssue) {
            // A definitive authenticated rejection or an unsent request can restore
            // empty public setup. After any possibly transmitted request, retain the
            // checkpoint because the desktop may already have committed enrollment.
            if ((rejected is EnrollmentRejected || rejected is EnrollmentNotSent) &&
                BuildConfig.ALLOW_STANDALONE_PROFILE &&
                (existing == null || existing.endpoint.pin.isEmpty())) {
                ledger.restoreRejectedInitialEnrollment(endpoint)
            }
            throw rejected
        } catch (offline: IOException) {
            if (offline is DesktopLinkIssue) throw offline
            throw DesktopUnavailable("Pairing could not be confirmed. Retry with this same desktop; your draft and enrollment checkpoint remain saved.")
        }
        requireDesktopEdition(reply)
        ledger.finishEnrollment(reply, desktopPublicKey ?: "")
    }

    fun sync(manual: String = "", updateRecovery: Boolean = false) {
        val saved = ledger.enrollment()?.takeIf { it.ready }?.endpoint ?: error("Pair with the authorized desktop.")
        val endpoint = if (manual.isBlank()) saved else {
            val pair = manual.trim().split(':', limit = 2)
            require(pair.size == 2) { "Enter the desktop IPv4 address and port." }
            endpoint(pair[0], pair[1].toIntOrNull() ?: 0, saved.pin)
        }
        val attempted = mutableSetOf<Endpoint>()
        var lastFailure: IOException? = null
        fun attempt(candidate: Endpoint?): Boolean {
            if (candidate == null || !attempted.add(candidate)) return false
            try {
                exchange(candidate, updateRecovery)
                return true
            } catch (rejected: WitnessRejected) {
                ledger.quarantine()
                throw rejected
            } catch (issue: DesktopLinkIssue) {
                throw issue
            } catch (offline: IOException) {
                lastFailure = offline
                return false
            }
        }
        if (attempt(endpoint)) return
        if (manual.isBlank()) {
            if (attempt(locate(saved.pin))) return
            if (attempt(locateOffer(saved.pin))) return
        }
        throw lastFailure ?: IOException("The paired desktop is unavailable.")
    }

    private fun exchange(endpoint: Endpoint, updateRecovery: Boolean) {
        val epoch = ledger.enrollment()!!.epoch
        val capability = mobileDocument(endpoint, JSONObject().put("epoch", epoch))
        check(capability.optInt("protocol") == 1) { "Update the paired Windows integration before synchronizing." }
        for (round in 0 until 16) {
            val nonce = UUID.randomUUID().toString()
            val reply = post(endpoint, "/pilot/exchange", ledger.exchange(nonce, updateRecovery && round == 0))
            requireDesktopEdition(reply)
            check(reply.getString("nonce") == nonce) { "The desktop response did not match this exchange." }
            desktopPublicKey?.let { ledger.recordDesktopKey(it) }
            val caughtUp = ledger.acknowledge(reply, endpoint)
            authenticatedExchanges += 1
            moreWork = !caughtUp
            wakeRevision = reply.optString("wakeRevision").takeIf { it.isNotEmpty() }
            val uploaded = uploadOriginals(endpoint, epoch, reply)
            val downloaded = downloadDesktopOriginals(reply, endpoint)
            if (!caughtUp || uploaded || downloaded) {
                moreWork = true
                continue
            }
            if (updateRecovery) return
            val requests = reply.getJSONArray("requests")
            if (requests.length() == 0) return
            for (index in 0 until requests.length()) {
                val request = requests.getJSONObject(index)
                val date = request.getString("date")
                val actualDate = ledger.businessDay()
                if (date == actualDate) {
                    val draft = request.optJSONObject("draft")
                    if (draft != null) ledger.issueBill(draft, "desktop", request.optJSONObject("profile"), request.optLong("profileRevision", 1))
                    else if (reply.optInt("billing") != 2) ledger.issue(request.getString("id"), date, "desktop")
                }
            }
            moreWork = true
        }
    }

    private fun downloadDesktopOriginals(reply: JSONObject, endpoint: Endpoint): Boolean {
        val available = reply.optJSONArray("desktopOriginalsAvailable") ?: return false
        val originals = Originals(context)
        var changed = false
        for (i in 0 until available.length()) {
            val item = available.getJSONObject(i)
            val id = item.getString("id")
            val digest = item.getString("sha256")
            if (originals.present(id)) continue
            val (bytes, fetchedDigest) = fetchOriginal(id, endpoint)
            check(fetchedDigest == digest) { "Desktop original PDF digest mismatch." }
            originals.save(id, bytes, digest)
            ledger.bindOriginal(id, digest)
            changed = true
        }
        return changed
    }

    private fun uploadOriginals(endpoint: Endpoint, epoch: String, exchange: JSONObject): Boolean {
        val pending = exchange.optJSONArray("originalsWanted") ?: return false
        val originals = Originals(context)
        var changed = false
        for (i in 0 until pending.length()) {
            val id = pending.getString(i)
            val receipt = ledger.documentReceipt(id)
            val file = originals.local(receipt, ledger)
            val digest = ledger.boundOriginal(id)!!
            val size = file.length().toInt()
            check(size in 101..(16 * 1024 * 1024))
            val manifest = JSONObject().put("epoch", epoch).put("id", id).put("template", BillRules.TEMPLATE)
                .put("sha256", digest).put("size", size)
            var offset = mobileDocument(endpoint, manifest).getInt("offset")
            check(offset in 0..size) { "Invalid desktop document checkpoint." }
            java.io.RandomAccessFile(file, "r").use { input ->
                input.seek(offset.toLong())
                while (offset < size) {
                    val bytes = ByteArray(minOf(128 * 1024, size - offset))
                    input.readFully(bytes)
                    val block = JSONObject(manifest.toString()).put("offset", offset)
                        .put("bytes", android.util.Base64.encodeToString(bytes, android.util.Base64.NO_WRAP))
                    val next = mobileDocument(endpoint, block).getInt("offset")
                    check(next == offset + bytes.size) { "The desktop returned an invalid document checkpoint." }
                    offset = next
                    changed = true
                }
            }
        }
        return changed
    }

    private fun mobileDocument(endpoint: Endpoint, body: JSONObject): JSONObject {
        val nonce = UUID.randomUUID().toString()
        val reply = post(endpoint, "/pilot/mobile-original", body.put("nonce", nonce))
        check(reply.getString("nonce") == nonce) { "The original PDF acknowledgement did not match." }
        return reply
    }

    fun fetchOriginal(id: String, overrideEndpoint: Endpoint? = null): Pair<ByteArray, String> {
        val endpoint = overrideEndpoint ?: ledger.enrollment()?.takeIf { it.ready }?.endpoint ?: error("Pair with the authorized desktop.")
        val result = java.io.ByteArrayOutputStream()
        var size = 0
        var digest = ""
        do {
            val nonce = UUID.randomUUID().toString()
            val request = JSONObject().put("epoch", ledger.enrollment()!!.epoch).put("id", id)
                .put("nonce", nonce).put("offset", result.size())
            val response = post(endpoint, "/pilot/original", request)
            check(response.getString("nonce") == nonce) { "The original PDF download did not match this request." }
            check(!response.optBoolean("pending")) { "The archived original is not ready. Retry after synchronization." }
            check(response.getString("id") == id && response.getInt("offset") == result.size()) {
                "The original PDF download contained a different invoice."
            }
            if (size == 0) {
                size = response.getInt("size")
                digest = response.getString("sha256")
                check(size in 101..(16 * 1024 * 1024) && HEX.matches(digest)) { "Invalid original PDF metadata." }
            }
            check(response.getInt("size") == size && response.getString("sha256") == digest) {
                "The archived original changed during retrieval."
            }
            val chunk = android.util.Base64.decode(response.getString("bytes"), android.util.Base64.DEFAULT)
            check(chunk.isNotEmpty() && result.size() + chunk.size <= size) { "Invalid original PDF block." }
            result.write(chunk)
        } while (result.size() < size)
        return result.toByteArray() to digest
    }

    private fun post(endpoint: Endpoint, path: String, body: JSONObject, timeout: Int = 3_000): JSONObject {
        val pinned = SSLContext.getInstance("TLS").apply {
            init(null, arrayOf(object : X509TrustManager {
                override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()

                override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
                    throw CertificateException("Unexpected client certificate")
                }

                override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                    val peer = chain.firstOrNull() ?: throw CertificateException("No desktop certificate")
                    if (hash(peer.encoded) != endpoint.pin) throw CertificateException("Unexpected desktop certificate")
                    peer.checkValidity()
                    desktopPublicKey = android.util.Base64.encodeToString(peer.publicKey.encoded, android.util.Base64.NO_WRAP)
                }
            }), SecureRandom())
        }
        val url = URL("https://" + endpoint.host + ":" + endpoint.port + path)
        // A Wi-Fi LAN without internet may not be Android's default network.
        val destination = InetAddress.getByName(endpoint.host)
        val localNetwork = connectivity.allNetworks.firstOrNull { network ->
            val capabilities = connectivity.getNetworkCapabilities(network)
            val localTransport = capabilities?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true ||
                capabilities?.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) == true
            localTransport && connectivity.getLinkProperties(network)?.routes?.any { route ->
                !route.isDefaultRoute && !route.hasGateway() && route.matches(destination)
            } == true
        }
        val connection = (localNetwork?.openConnection(url, Proxy.NO_PROXY)
            ?: url.openConnection(Proxy.NO_PROXY)) as HttpsURLConnection
        try {
            connection.sslSocketFactory = pinned.socketFactory
            // The physically scanned SHA-256 certificate pin is the desktop identity across address changes.
            connection.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
            connection.connectTimeout = 2_000
            connection.readTimeout = timeout
            connection.instanceFollowRedirects = false
            connection.requestMethod = "POST"
            val bytes = body.put("edition", BuildConfig.EDITION_ID).toString().toByteArray(Charsets.UTF_8)
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("X-Counter-Signature", ledger.sign(bytes))
            connection.doOutput = true
            connection.setFixedLengthStreamingMode(bytes.size)
            val requestBody = try {
                connection.outputStream
            } catch (failure: IOException) {
                // No request body has been handed to the stream, so the peer cannot
                // validate and commit this signed enrollment payload.
                if (path == "/pilot/enroll") throw EnrollmentNotSent()
                throw failure
            }
            requestBody.use { it.write(bytes) }
            when (connection.responseCode) {
                200 -> return connection.inputStream.use { input ->
                    val result = java.io.ByteArrayOutputStream()
                    val chunk = ByteArray(4096)
                    while (true) {
                        val count = input.read(chunk)
                        if (count < 0) break
                        if (result.size() + count > 512 * 1024) throw IOException("Desktop response exceeds pilot limit.")
                        result.write(chunk, 0, count)
                    }
                    JSONObject(result.toString("UTF-8"))
                }
                404 -> if (path == "/pilot/mobile-original")
                    throw DesktopLinkIssue("Update the original paired Windows pilot to Phase 02B, then try again.")
                409 -> {
                    if (path == "/pilot/enroll")
                        throw EnrollmentRejected()
                    if (path == "/pilot/exchange") throw WitnessRejected()
                    if (path == "/pilot/mobile-original" && !body.has("id"))
                        throw DesktopLinkIssue("This Windows copy has no matching enrollment. Open the original paired Windows witness.")
                }
            }
            throw IOException("Desktop did not accept the request.")
        } finally {
            connection.disconnect()
        }
    }

    @Suppress("DEPRECATION")
    private fun locate(pin: String): Endpoint? {
        val result = AtomicReference<Endpoint>()
        val resolved = CountDownLatch(1)
        val resolving = java.util.concurrent.atomic.AtomicBoolean()
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(type: String) {}
            override fun onDiscoveryStopped(type: String) {}
            override fun onStartDiscoveryFailed(type: String, code: Int) { resolved.countDown() }
            override fun onStopDiscoveryFailed(type: String, code: Int) {}
            override fun onServiceLost(service: NsdServiceInfo) {}

            override fun onServiceFound(service: NsdServiceInfo) {
                if (resolved.count == 0L || !service.serviceName.startsWith(BuildConfig.NSD_PREFIX + pin.take(12))
                    || service.serviceType.trimEnd('.') != SERVICE.trimEnd('.')
                    || !resolving.compareAndSet(false, true)) return
                discovery.resolveService(service, object : NsdManager.ResolveListener {
                    override fun onResolveFailed(service: NsdServiceInfo, code: Int) {
                        resolving.set(false)
                    }

                    override fun onServiceResolved(service: NsdServiceInfo) {
                        val candidate = service.host?.hostAddress ?: ""
                        try {
                            result.set(endpoint(candidate, service.port, pin))
                            resolved.countDown()
                        } catch (invalid: IllegalArgumentException) {
                            resolving.set(false)
                        }
                    }
                })
            }
        }
        try {
            discovery.discoverServices(SERVICE, NsdManager.PROTOCOL_DNS_SD, listener)
        } catch (_: SecurityException) {
            throw DesktopLinkIssue("Allow Local network access in Android Settings for " + BuildConfig.BRAND_NAME + ".")
        } catch (_: IllegalArgumentException) {
            return null
        } catch (_: IllegalStateException) {
            return null
        }
        try {
            resolved.await(3500, TimeUnit.MILLISECONDS)
        } finally {
            try {
                discovery.stopServiceDiscovery(listener)
            } catch (_: IllegalArgumentException) {
                // Android may already have stopped discovery.
            }
        }
        return result.get()
    }

    private fun locateOffer(pin: String): Endpoint? {
        // Bounded receive window, used only during a foreground reconnect attempt.
        val deadline = SystemClock.elapsedRealtime() + 4_500
        try {
            DatagramSocket(null).use { socket ->
                socket.bind(InetSocketAddress(DiscoveryOffer.PORT))
                val buffer = ByteArray(1501)
                while (SystemClock.elapsedRealtime() < deadline) {
                    socket.soTimeout = (deadline - SystemClock.elapsedRealtime()).coerceAtLeast(1).toInt()
                    val packet = DatagramPacket(buffer, buffer.size)
                    socket.receive(packet)
                    val hint = DiscoveryOffer.verify(packet.data.copyOf(packet.length),
                        packet.address.hostAddress ?: "", pin) ?: continue
                    return endpoint(hint.host, hint.port, pin)
                }
            }
        } catch (_: SocketTimeoutException) {
            return null
        } catch (_: IOException) {
            return null
        }
        return null
    }

    private fun endpoint(host: String, port: Int, pin: String): Endpoint {
        require(DiscoveryOffer.privateIpv4(host) && port in 1..65535) {
            "Use a private desktop IPv4 address and its shown port."
        }
        return Endpoint(host, port, pin)
    }

    private fun requireDesktopEdition(reply: JSONObject) {
        val remote = reply.optString("edition", "")
        if (BuildConfig.EDITION_ID == "public") {
            if (remote != "public") {
                throw DesktopLinkIssue("This desktop belongs to a different edition. Pair only with " + BuildConfig.BRAND_NAME + " Desktop.")
            }
        } else if (remote.isNotEmpty() && remote != BuildConfig.EDITION_ID) {
            throw DesktopLinkIssue("Cross-edition pairing or synchronization is not allowed.")
        }
        val remoteMode = reply.optString("mode", "")
        if (remoteMode.isNotEmpty()) {
            val expectedMode = if (ledger.productionMode) "production" else "candidate"
            if (remoteMode != expectedMode) {
                throw DesktopLinkIssue("Cross-environment pairing or synchronization is not allowed.")
            }
        } else if (ledger.productionMode) {
            throw DesktopLinkIssue("Production Desktop Link requires a matching production desktop.")
        }
    }

    private companion object {
        val HEX = Regex("[0-9a-f]{64}")
        val SERVICE = BuildConfig.NSD_SERVICE
    }
}
