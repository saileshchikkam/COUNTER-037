package com.counter.mobile.pilot

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import java.io.File
import java.security.MessageDigest
import org.json.JSONObject

/** Optional user-selected export copies; never changes the protected original store. */
internal class DocumentDestination(private val context: Context, private val production: Boolean = false) {
    private val resolver = context.contentResolver
    private val preferences = context.getSharedPreferences(if (production) "production-document-destination" else "document-destination", Context.MODE_PRIVATE)
    private val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
    private fun selected(): Uri? = preferences.getString("tree", null)?.let(Uri::parse)
    private fun document(tree: Uri): Uri = DocumentsContract.buildDocumentUriUsingTree(
        tree, DocumentsContract.getTreeDocumentId(tree))

    private fun permitted(tree: Uri): Boolean = resolver.persistedUriPermissions.any {
        it.uri == tree && it.isReadPermission && it.isWritePermission
    }

    private fun name(uri: Uri): String? = resolver.query(
        uri, arrayOf(DocumentsContract.Document.COLUMN_DISPLAY_NAME), null, null, null
    )?.use { if (it.moveToFirst()) it.getString(0) else null }

    fun describe(): JSONObject {
        val tree = selected() ?: return JSONObject().put("folder", "Downloads / " + BuildConfig.DOWNLOAD_SUBDIR + if (production) " / Production" else "")
            .put("valid", true).put("custom", false)
        val label = runCatching { if (permitted(tree)) name(document(tree)) else null }.getOrNull()
        return JSONObject().put("folder", label ?: "Selected folder unavailable")
            .put("valid", label != null).put("custom", true)
    }

    fun picker(): Intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
        addFlags(flags or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION or Intent.FLAG_GRANT_PREFIX_URI_PERMISSION)
        selected()?.let { putExtra(DocumentsContract.EXTRA_INITIAL_URI, document(it)) }
    }

    fun set(tree: Uri, granted: Int): JSONObject {
        require(DocumentsContract.isTreeUri(tree) && granted and flags == flags) {
            "Choose a folder with permission to read and write documents."
        }
        val prior = selected()
        resolver.takePersistableUriPermission(tree, flags)
        try {
            check(permitted(tree) && name(document(tree)) != null) { "The selected folder is unavailable." }
            check(preferences.edit().putString("tree", tree.toString()).commit())
        } catch (failure: Exception) {
            if (tree != prior) runCatching { resolver.releasePersistableUriPermission(tree, flags) }
            throw failure
        }
        if (prior != null && prior != tree) runCatching { resolver.releasePersistableUriPermission(prior, flags) }
        return describe()
    }

    fun reset(): JSONObject {
        val prior = selected()
        check(preferences.edit().remove("tree").commit())
        if (prior != null) runCatching { resolver.releasePersistableUriPermission(prior, flags) }
        return describe()
    }

    fun copy(id: String, number: String, name: String, original: File): DownloadedPdf? {
        val tree = selected() ?: return null
        check(permitted(tree)) { "Export folder permission was removed. Choose it again in Documents and Storage." }
        val destination = DocumentsContract.createDocument(resolver, document(tree), "application/pdf", name)
            ?: error("The selected folder is unavailable. Choose a different export folder.")
        try {
            checkNotNull(resolver.openOutputStream(destination, "w")) { "Could not open the selected document." }.use { out ->
                original.inputStream().use { it.copyTo(out) }
            }
            fun digest(input: java.io.InputStream): ByteArray = input.use {
                val hash = MessageDigest.getInstance("SHA-256")
                val buffer = ByteArray(64 * 1024)
                while (true) {
                    val count = it.read(buffer)
                    if (count < 0) break
                    hash.update(buffer, 0, count)
                }
                hash.digest()
            }
            val copied = checkNotNull(resolver.openInputStream(destination)) { "Could not verify the export." }
            check(MessageDigest.isEqual(digest(original.inputStream()), digest(copied))) {
                "Exported PDF checksum did not match."
            }
            return DownloadedPdf(id, number, this.name(destination) ?: name, destination)
        } catch (failure: Exception) {
            runCatching { DocumentsContract.deleteDocument(resolver, destination) }
            throw failure
        }
    }
}
