package com.counter.mobile.pilot

import java.io.ByteArrayInputStream
import java.security.MessageDigest
import java.security.Signature
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.util.Base64

internal data class DiscoveryHint(val host: String, val port: Int)

internal object DiscoveryOffer {
    const val PORT = BuildConfig.DISCOVERY_PORT
    private const val MARKER = BuildConfig.DISCOVERY_MARKER

    fun privateIpv4(host: String): Boolean {
        val parts = host.split('.').map { it.toIntOrNull() ?: -1 }
        return parts.size == 4 && parts.all { it in 0..255 } && parts.joinToString(".") == host &&
            (parts[0] == 10 || (parts[0] == 172 && itIn16To31(parts[1])) ||
                (parts[0] == 192 && parts[1] == 168))
    }

    private fun itIn16To31(value: Int): Boolean = value in 16..31

    fun verify(packet: ByteArray, source: String, pin: String, expectedMarker: String = MARKER): DiscoveryHint? = runCatching {
        require(packet.size in 1..1500 && privateIpv4(source) &&
            pin.matches(Regex("[0-9a-f]{64}")))
        val fields = packet.toString(Charsets.US_ASCII).split('\n')
        require(fields.size == 5 && fields[0] == expectedMarker && fields[1] == source)
        val port = fields[2].toInt()
        require(port in 1..65535 && fields[2] == port.toString())
        val identity = Base64.getDecoder().decode(fields[3])
        val cert = CertificateFactory.getInstance("X.509")
            .generateCertificate(ByteArrayInputStream(identity)) as X509Certificate
        val expected = pin.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
        require(MessageDigest.isEqual(MessageDigest.getInstance("SHA-256").digest(cert.encoded), expected))
        cert.checkValidity()
        val signed = fields.take(3).joinToString("\n").toByteArray(Charsets.US_ASCII)
        val verifier = Signature.getInstance("SHA256withECDSA")
        verifier.initVerify(cert.publicKey)
        verifier.update(signed)
        require(verifier.verify(Base64.getDecoder().decode(fields[4])))
        DiscoveryHint(source, port)
    }.getOrNull()
}
