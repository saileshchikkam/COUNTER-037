package com.counter.mobile.pilot

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import javax.crypto.SecretKey

internal const val ZERO = "0000000000000000000000000000000000000000000000000000000000000000"

internal fun hash(data: ByteArray): String =
    com.counter.mobile.link.Probe.hex(MessageDigest.getInstance("SHA-256").digest(data))

internal class PilotKeys(internal val namespace: String = "counter-mobile-pilot") {
    private val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    private val device = namespace + "-device-1"
    private val prefix = namespace + "-fence-"
    private val quarantine = namespace + "-recovery-required"

    fun createIdentity() {
        check(!store.containsAlias(device) && fences().isEmpty()) { "Identity requires explicit recovery." }
        KeyPairGenerator.getInstance("EC", "AndroidKeyStore").apply {
            initialize(
                KeyGenParameterSpec.Builder(device, KeyProperties.PURPOSE_SIGN)
                    .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256)
                    .build()
            )
            generateKeyPair()
        }
    }

    fun publicKey(): String =
        Base64.encodeToString(checkNotNull(store.getCertificate(device)).publicKey.encoded, Base64.NO_WRAP)

    fun sign(message: ByteArray): String {
        val key = store.getKey(device, null) as? PrivateKey ?: error("Recovery required. Device key is missing.")
        val signature = Signature.getInstance("SHA256withECDSA").run {
            initSign(key)
            update(message)
            sign()
        }
        return Base64.encodeToString(signature, Base64.NO_WRAP)
    }

    fun fences(): Set<String> = store.aliases().toList()
        .filter { it.startsWith(prefix) }.map { it.removePrefix(prefix) }.toSet()

    fun isQuarantined(): Boolean = store.containsAlias(quarantine)

    fun quarantine() {
        if (!isQuarantined()) createSecret(quarantine)
    }

    fun createFence(id: String) = createSecret(prefix + id)

    private fun createSecret(alias: String) {
        KeyGenerator.getInstance("HmacSHA256", "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN).build())
            generateKey()
        }
    }

    fun removeFence(id: String) {
        store.deleteEntry(prefix + id)
        check(!store.containsAlias(prefix + id)) { "Could not retire the previous checkpoint key." }
    }

    fun tag(id: String, epoch: String, cursor: Long, head: String): String {
        val key = store.getKey(prefix + id, null) as? SecretKey ?: error("Checkpoint key is missing.")
        val proof = Mac.getInstance("HmacSHA256").run {
            init(key)
            doFinal("counter-fence-v1|$epoch|$cursor|$head".toByteArray(Charsets.UTF_8))
        }
        return Base64.encodeToString(proof, Base64.NO_WRAP)
    }
}
