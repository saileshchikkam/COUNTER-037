package com.counter.mobile.pilot

import android.app.Activity
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.pdf.PdfRenderer
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.PrintManager
import android.provider.MediaStore
import android.view.Gravity
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.util.UUID
import org.json.JSONObject

internal data class DownloadedPdf(val id: String, val number: String, val name: String, val uri: android.net.Uri) {
    fun json() = org.json.JSONObject().put("id", id).put("number", number).put("name", name)
}
internal class Originals(private val context: Context, private val production: Boolean = false) {
    private val folder = File(context.filesDir, if (production) "production-originals" else "phase02-originals").apply { mkdirs() }

    fun save(id: String, data: ByteArray, digest: String): File {
        validateId(id)
        check(hash(data) == digest) { "The downloaded original PDF failed verification." }
        verified(id)?.let {
            check(hash(it.readBytes()) == digest) { "An original PDF already exists and differs." }
            return it
        }
        val target = File(folder, "$id.pdf")
        if (target.exists()) {
            check(hash(target.readBytes()) == digest) { "The existing original was retained for recovery." }
        } else {
            val temporary = File.createTempFile("counter-pdf-", ".tmp", folder)
            try {
                FileOutputStream(temporary).use { output -> output.write(data); output.fd.sync() }
                java.nio.file.Files.move(temporary.toPath(), target.toPath(), java.nio.file.StandardCopyOption.ATOMIC_MOVE)
            } finally {
                temporary.delete()
            }
        }
        val proof = File(folder, "$id.sha256")
        val temporaryProof = File.createTempFile("counter-proof-", ".tmp", folder)
        try {
            FileOutputStream(temporaryProof).use { output -> output.write(digest.toByteArray(Charsets.US_ASCII)); output.fd.sync() }
            java.nio.file.Files.move(temporaryProof.toPath(), proof.toPath(), java.nio.file.StandardCopyOption.ATOMIC_MOVE)
        } finally {
            temporaryProof.delete()
        }
        return target
    }

    fun local(receipt: org.json.JSONObject, ledger: PilotLedger): File {
        val id = receipt.getString("id")
        require(receipt.optString("originalSource") == "android-v1" && production == ledger.productionMode &&
            receipt.getBoolean("synthetic") == !production)
        if (production) check(ledger.documentReceipt(id).toString() == receipt.toString()) {
            "A production original requires the committed production receipt."
        }
        validateId(id)
        val bound = ledger.boundOriginal(id)
        val existing = verified(id)
        val file = if (existing != null) {
            existing
        } else {
            val target = File(folder, "$id.pdf")
            check(target.isFile || bound == null) { "The published original is missing. Recover its verified copy." }
            val bytes = if (target.isFile) target.readBytes() else InvoicePdf(context).render(receipt, production)
            val digest = hash(bytes)
            check(bound == null || bound == digest) { "The original checksum differs. Preserve it for recovery." }
            save(id, bytes, digest)
        }
        ledger.bindOriginal(id, File(folder, "$id.sha256").readText())
        return file
    }

    fun present(id: String): Boolean = File(folder, "$id.pdf").isFile && File(folder, "$id.sha256").isFile

    fun verified(id: String): File? {
        validateId(id)
        val file = File(folder, "$id.pdf")
        val proof = File(folder, "$id.sha256")
        if (!file.isFile || !proof.isFile) return null
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        check(com.counter.mobile.link.Probe.hex(digest.digest()) == proof.readText()) {
            "The saved original failed verification. Preserve it for recovery."
        }
        return file
    }

    // The caller provides a checksum-verified immutable original. Only its first page is rendered.
    fun thumbnail(file: File): org.json.JSONObject =
        PdfRenderer(ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)).use { renderer ->
            renderer.openPage(0).use { page ->
                val width = 540
                val height = (width.toLong()*page.height/page.width).toInt().coerceIn(1,1400)
                val image = Bitmap.createBitmap(width,height,Bitmap.Config.ARGB_8888)
                try {
                    image.eraseColor(Color.WHITE)
                    page.render(image,null,null,PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    val output = ByteArrayOutputStream()
                    check(image.compress(Bitmap.CompressFormat.PNG,100,output))
                    org.json.JSONObject().put("data",android.util.Base64.encodeToString(output.toByteArray(),android.util.Base64.NO_WRAP))
                        .put("ratio",page.width.toDouble()/page.height).put("pages",renderer.pageCount)
                } finally { image.recycle() }
            }
        }

    fun action(activity: Activity, id: String, file: File, action: String, receipt: JSONObject, includeName: Boolean, dark: Boolean): DownloadedPdf? {
        val invoiceNumber = receipt.getString("number").trim()
        require(Regex("[A-Za-z0-9/_-]{1,32}").matches(invoiceNumber))
        val name = pdfFilename(receipt, includeName)
        when (action) {
            "download" -> {
                DocumentDestination(context, production).copy(id, invoiceNumber, name, file)?.let { return it }
                val issued = java.time.LocalDate.parse(receipt.getString("date"))
                val fiscalStart = issued.year - if (issued.monthValue < 4) 1 else 0
                val month = issued.format(java.time.format.DateTimeFormatter.ofPattern("uuuu-MM MMMM", java.util.Locale.ENGLISH))
                val relative = Environment.DIRECTORY_DOWNLOADS + "/" + BuildConfig.DOWNLOAD_SUBDIR +
                    (if (production) "/Production" else "") + "/FY " + fiscalStart + "-" + (fiscalStart + 1) + "/" + month + "/" + issued + "/Invoices"
                val resolver = context.contentResolver
                val fields = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, name)
                    put(MediaStore.Downloads.MIME_TYPE, "application/pdf")
                    put(MediaStore.Downloads.RELATIVE_PATH, relative)
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, fields)
                    ?: error("Android Downloads is unavailable.")
                try {
                    val output = resolver.openOutputStream(uri) ?: error("Could not open Android Downloads.")
                    output.use { dst -> file.inputStream().use { it.copyTo(dst) } }
                    val expected = hash(file.readBytes())
                    val digest = MessageDigest.getInstance("SHA-256")
                    val readBack = resolver.openInputStream(uri) ?: error("Could not verify the downloaded PDF.")
                    readBack.use { input ->
                        val block = ByteArray(64 * 1024)
                        while (true) { val count = input.read(block); if (count < 0) break; digest.update(block,0,count) }
                    }
                    check(com.counter.mobile.link.Probe.hex(digest.digest()) == expected) { "Downloaded PDF checksum did not match." }
                    val completed = ContentValues().apply {
                        put(MediaStore.Downloads.IS_PENDING, 0)
                        put(MediaStore.Downloads.DATE_MODIFIED, System.currentTimeMillis() / 1000L)
                        put(MediaStore.Downloads.SIZE, file.length())
                    }
                    check(resolver.update(uri, completed, null, null) == 1)
                    val (actualName, actualPath) = resolver.query(
                        uri,
                        arrayOf(MediaStore.Downloads.DISPLAY_NAME, MediaStore.MediaColumns.DATA),
                        null, null, null
                    )?.use {
                        if (it.moveToFirst()) (it.getString(0) ?: name) to it.getString(1) else name to null
                    } ?: (name to null)
                    if (!actualPath.isNullOrBlank()) {
                        android.media.MediaScannerConnection.scanFile(context, arrayOf(actualPath), arrayOf("application/pdf"), null)
                    }
                    return DownloadedPdf(id, invoiceNumber, actualName, uri)
                } catch (failure: Exception) {
                    resolver.delete(uri, null, null)
                    throw failure
                }
            }
            "open" -> activity.runOnUiThread {
                activity.startActivity(Intent(activity, OriginalPreviewActivity::class.java).putExtra("invoice", id).putExtra("number", invoiceNumber).putExtra("dark", dark).putExtra("production", production))
            }
            "share" -> {
                val shareDir = File(context.cacheDir, if (production) "shared-production-originals" else "shared-originals").apply { mkdirs() }
                shareDir.listFiles()?.forEach { old -> if (old.name != name) old.delete() }
                val staged = File(shareDir, name)
                val temp = File.createTempFile("share-", ".tmp", shareDir)
                try {
                    file.inputStream().use { input ->
                        FileOutputStream(temp).use { output -> input.copyTo(output); output.fd.sync() }
                    }
                    check(hash(temp.readBytes()) == hash(file.readBytes())) { "Shared PDF verification failed." }
                    if (staged.exists()) staged.delete()
                    check(temp.renameTo(staged)) { "Could not prepare the PDF for sharing." }
                } finally {
                    temp.delete()
                }
                val uri = FileProvider.getUriForFile(context, context.packageName + ".originals", staged)
                activity.runOnUiThread {
                    val send = Intent(Intent.ACTION_SEND).apply {
                        type = "application/pdf"
                        putExtra(Intent.EXTRA_STREAM, uri)
                        putExtra(Intent.EXTRA_SUBJECT, name)
                        putExtra(Intent.EXTRA_TITLE, name)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        clipData = android.content.ClipData.newRawUri(name, uri)
                    }
                    activity.startActivity(Intent.createChooser(send, "Share PDF"))
                }
            }
            "print" -> activity.runOnUiThread {
                activity.getSystemService(PrintManager::class.java).print(name, object : PrintDocumentAdapter() {
                    override fun onLayout(old: PrintAttributes?, new: PrintAttributes?, signal: CancellationSignal,
                                          callback: LayoutResultCallback, extras: Bundle?) {
                        if (signal.isCanceled) callback.onLayoutCancelled()
                        else callback.onLayoutFinished(PrintDocumentInfo.Builder(name)
                            .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT).build(), old != new)
                    }
                    override fun onWrite(pages: Array<out PageRange>, destination: ParcelFileDescriptor,
                                         signal: CancellationSignal, callback: WriteResultCallback) {
                        try {
                            if (signal.isCanceled) { callback.onWriteCancelled(); return }
                            ParcelFileDescriptor.AutoCloseOutputStream(destination).use { dst ->
                                file.inputStream().use { it.copyTo(dst) }
                            }
                            if (signal.isCanceled) callback.onWriteCancelled()
                            else callback.onWriteFinished(arrayOf(PageRange.ALL_PAGES))
                        } catch (_: Exception) { callback.onWriteFailed("The original PDF could not be spooled.") }
                    }
                }, PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4).build())
            }
            else -> error("Choose an original PDF action.")
        }
        return null
    }

    fun openDownload(activity: Activity, download: DownloadedPdf, share: Boolean) {
        val intent = if (share) Intent(Intent.ACTION_SEND).apply {
            type="application/pdf"; putExtra(Intent.EXTRA_STREAM,download.uri)
        } else Intent(Intent.ACTION_VIEW).setDataAndType(download.uri,"application/pdf")
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        intent.clipData=android.content.ClipData.newRawUri(download.name,download.uri)
        activity.runOnUiThread {
            try { activity.startActivity(Intent.createChooser(intent, if(share) "Share PDF" else "Open PDF")) }
            catch (_: android.content.ActivityNotFoundException) {
                android.widget.Toast.makeText(activity,"Open the invoice in Android Downloads.",android.widget.Toast.LENGTH_LONG).show()
            }
        }
    }

    fun notifyDownload(download: DownloadedPdf) {
        val manager=context.getSystemService(android.app.NotificationManager::class.java)
        if (!manager.areNotificationsEnabled() ||
            context.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=android.content.pm.PackageManager.PERMISSION_GRANTED) return
        manager.createNotificationChannel(android.app.NotificationChannel(BuildConfig.NOTIFY_CHANNEL_ID, BuildConfig.NOTIFY_CHANNEL_NAME, android.app.NotificationManager.IMPORTANCE_DEFAULT))
        val intent=Intent(Intent.ACTION_VIEW).setDataAndType(download.uri,"application/pdf")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        intent.clipData=android.content.ClipData.newRawUri(download.name,download.uri)
        val open=android.app.PendingIntent.getActivity(context,download.uri.hashCode(),intent,
            android.app.PendingIntent.FLAG_IMMUTABLE or android.app.PendingIntent.FLAG_UPDATE_CURRENT)
        val notification=android.app.Notification.Builder(context, BuildConfig.NOTIFY_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_download_done).setContentTitle("Invoice "+download.number+" downloaded")
            .setContentText(download.name).setContentIntent(open).setAutoCancel(true).build()
        manager.notify(download.uri.hashCode(),notification)
    }

    private fun validateId(id: String) = require(UUID.fromString(id).toString() == id) { "Invalid invoice identity." }

    companion object {
        private val RESERVED_NAMES = setOf(
            "CON", "PRN", "AUX", "NUL",
            *(1..9).map { "COM$it" }.toTypedArray(),
            *(1..9).map { "LPT$it" }.toTypedArray(),
        )

        fun sanitizeCustomerName(rawName: String?, maxLen: Int = 72): String {
            var cleaned = java.text.Normalizer.normalize(rawName ?: "", java.text.Normalizer.Form.NFC)
            cleaned = cleaned.replace(Regex("[<>:\"/\\\\|?*\\u0000-\\u001f\\u007f]"), " ")
            val stripped = StringBuilder(cleaned.length)
            var index = 0
            while (index < cleaned.length) {
                val cp = cleaned.codePointAt(index)
                if (Character.getType(cp) != Character.FORMAT.toInt()) {
                    stripped.appendCodePoint(cp)
                }
                index += Character.charCount(cp)
            }
            cleaned = stripped.toString()
            while (cleaned.contains("..")) cleaned = cleaned.replace("..", " ")
            cleaned = cleaned.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
                .trim(' ', '.', '-', '_')
            if (cleaned.isEmpty()) return "Cash Customer"
            if (cleaned.length > maxLen) cleaned = cleaned.substring(0, maxLen).trim(' ', '.', '-', '_')
            if (cleaned.isEmpty()) return "Cash Customer"
            val dot = cleaned.indexOf('.')
            val head = (if (dot >= 0) cleaned.substring(0, dot) else cleaned).trim().uppercase(java.util.Locale.ROOT)
            if (head in RESERVED_NAMES) {
                cleaned = if (dot >= 0) "${cleaned.substring(0, dot)}_${cleaned.substring(dot)}" else "${cleaned}_"
            }
            return cleaned
        }

        fun pdfFilename(receipt: JSONObject, includeName: Boolean): String {
            val rawNumber = receipt.getString("number").trim()
            require(Regex("[A-Za-z0-9/_-]{1,32}").matches(rawNumber))
            val safeNumber = rawNumber.replace('/', '_')
            val day = java.time.LocalDate.parse(receipt.getString("date"))
                .format(java.time.format.DateTimeFormatter.ofPattern("dd-MM-yyyy"))
            if (!includeName) return "Invoice-$safeNumber-$day.pdf"
            val draftObj = receipt.optJSONObject("draft")
            val partyName = if (draftObj != null) {
                draftObj.optJSONObject("party")?.optString("name", "") ?: ""
            } else {
                receipt.optString("customer", "")
            }
            val suffix = "-$safeNumber-$day.pdf"
            val maxCustomer = (128 - suffix.length).coerceIn(16, 72)
            val customer = sanitizeCustomerName(partyName, maxCustomer)
            return "$customer$suffix"
        }
    }
}

/** The bitmap and zoom matrix belong only to the displayed page. */
private class ZoomPageView(context: Context) : androidx.appcompat.widget.AppCompatImageView(context) {
    private val transform = Matrix()
    private var minimum = 1f
    private var scale = 1f
    private val pinch = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(detector: ScaleGestureDetector): Boolean {
            val target = (scale * detector.scaleFactor).coerceIn(minimum,minimum*4f)
            transform.postScale(target/scale,target/scale,detector.focusX,detector.focusY)
            scale=target
            constrain()
            return true
        }
    })
    private val drag = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent) = true
        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, distanceX: Float, distanceY: Float): Boolean {
            if (!pinch.isInProgress) { transform.postTranslate(-distanceX,-distanceY); constrain() }
            return true
        }
        override fun onDoubleTap(e: MotionEvent): Boolean {
            if (scale > minimum*1.05f) fit()
            else { transform.postScale(2f,2f,e.x,e.y);scale=minimum*2f;constrain() }
            return true
        }
    })
    init { scaleType=ScaleType.MATRIX; contentDescription="Original invoice PDF page. Pinch to zoom." }

    fun display(bitmap: Bitmap) { setImageBitmap(bitmap); fit() }
    private fun fit() {
        val d=drawable ?: return
        if(width<=0||height<=0)return
        minimum=minOf(width.toFloat()/d.intrinsicWidth,height.toFloat()/d.intrinsicHeight)
        scale=minimum
        transform.reset()
        transform.postScale(scale,scale)
        constrain()
    }
    private fun constrain() {
        val d=drawable ?: return
        val bounds=RectF(0f,0f,d.intrinsicWidth.toFloat(),d.intrinsicHeight.toFloat())
        transform.mapRect(bounds)
        val dx=if(bounds.width()<=width) (width-bounds.width())/2-bounds.left
            else if(bounds.left>0) -bounds.left else if(bounds.right<width) width-bounds.right else 0f
        val dy=if(bounds.height()<=height) (height-bounds.height())/2-bounds.top
            else if(bounds.top>0) -bounds.top else if(bounds.bottom<height) height-bounds.bottom else 0f
        transform.postTranslate(dx,dy)
        imageMatrix=transform
    }
    override fun onSizeChanged(w:Int,h:Int,oldw:Int,oldh:Int) {super.onSizeChanged(w,h,oldw,oldh);fit()}
    override fun onTouchEvent(event: MotionEvent): Boolean {
        pinch.onTouchEvent(event)
        drag.onTouchEvent(event)
        if(event.actionMasked==MotionEvent.ACTION_UP)performClick()
        return true
    }
    override fun performClick()=super.performClick()
}

class OriginalPreviewActivity : Activity() {
    private var renderer: PdfRenderer? = null
    private var bitmap: Bitmap? = null
    private var pageIndex = 0

    private fun dp(value: Int) = (value*resources.displayMetrics.density).toInt()
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val dark=intent.getBooleanExtra("dark",false)
        val surface=Color.parseColor(if(dark)"#1C1C1C" else "#FFFFFF")
        val ink=Color.parseColor(if(dark)"#F5F5F5" else "#171717")
        val canvas=Color.parseColor(if(dark)"#121212" else "#F1F1F1")
        WindowCompat.setDecorFitsSystemWindows(window,false)
        window.isNavigationBarContrastEnforced=false
        WindowCompat.getInsetsController(window,window.decorView).apply {
            isAppearanceLightStatusBars=!dark
            isAppearanceLightNavigationBars=!dark
        }
        val root=LinearLayout(this).apply {orientation=LinearLayout.VERTICAL;setBackgroundColor(surface)}
        ViewCompat.setOnApplyWindowInsetsListener(root){view,insets ->
            val safe=insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            view.setPadding(safe.left,safe.top,safe.right,safe.bottom)
            insets
        }
        fun control(label:String,click:(View)->Unit)=Button(this).apply {
            text=label; isAllCaps=false; textSize=14f; setTextColor(ink); minHeight=dp(48); minWidth=dp(48)
            val shape=android.graphics.drawable.GradientDrawable().apply {
                setColor(surface)
                cornerRadius=dp(8).toFloat()
                setStroke(dp(1),Color.parseColor(if(dark)"#8B8B8B" else "#707070"))
            }
            val ripple=android.content.res.ColorStateList.valueOf(Color.parseColor(if(dark)"#33FFFFFF" else "#22000000"))
            background=android.graphics.drawable.RippleDrawable(ripple,shape,null)
            stateListAnimator=null
            elevation=0f
            setPadding(dp(12),dp(6),dp(12),dp(6))
            typeface=Typeface.createFromAsset(assets,"fonts/google-sans-flex-600.ttf")
            setOnClickListener(click)
        }
        val controls=LinearLayout(this).apply {
            orientation=LinearLayout.HORIZONTAL; gravity=Gravity.CENTER_VERTICAL; setPadding(dp(12),dp(4),dp(16),dp(4))
        }
        val back=control("Back"){finish()}.apply{contentDescription="Back to invoice details"}
        controls.addView(back)
        val heading=TextView(this).apply {
            text="Invoice "+intent.getStringExtra("number").orEmpty()
            textSize=18f;typeface=Typeface.createFromAsset(assets,"fonts/google-sans-flex-700.ttf");setTextColor(ink);setPadding(dp(12),0,0,0)
        }
        controls.addView(heading,LinearLayout.LayoutParams(0,-2,1f))
        root.addView(controls)
        val image=ZoomPageView(this).apply{setBackgroundColor(canvas)}
        root.addView(image,LinearLayout.LayoutParams(-1,0,1f))
        val status=TextView(this).apply{setTextColor(ink);textSize=13f;typeface=Typeface.createFromAsset(assets,"fonts/google-sans-flex-500.ttf");gravity=Gravity.CENTER;setPadding(dp(12),dp(6),dp(12),dp(6))}
        root.addView(status)
        val footer=LinearLayout(this).apply{orientation=LinearLayout.HORIZONTAL;gravity=Gravity.CENTER;setPadding(dp(16),0,dp(16),dp(8))}
        val previous=control("Previous"){}
        val next=control("Next"){}
        footer.addView(previous,LinearLayout.LayoutParams(0,-2,1f))
        footer.addView(next,LinearLayout.LayoutParams(0,-2,1f))
        root.addView(footer)
        setContentView(root)
        ViewCompat.requestApplyInsets(root)
        try {
            val original=Originals(this, intent.getBooleanExtra("production", false)).verified(intent.getStringExtra("invoice").orEmpty()) ?: error("Original pending.")
            val document=PdfRenderer(ParcelFileDescriptor.open(original,ParcelFileDescriptor.MODE_READ_ONLY))
            renderer=document
            pageIndex=(savedInstanceState?.getInt("page")?:0).coerceIn(0,document.pageCount-1)
            footer.visibility=if(document.pageCount>1)View.VISIBLE else View.GONE
            fun draw() {
                document.openPage(pageIndex).use { source ->
                    val width=minOf(resources.displayMetrics.widthPixels*2,1600)
                    val height=(width.toLong()*source.height/source.width).toInt()
                    val rendered=Bitmap.createBitmap(width,height,Bitmap.Config.ARGB_8888)
                    rendered.eraseColor(Color.WHITE)
                    source.render(rendered,null,null,PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    image.display(rendered)
                    bitmap?.recycle()
                    bitmap=rendered
                }
                status.text="Page "+(pageIndex+1)+" of "+document.pageCount
                previous.isEnabled=pageIndex>0;previous.alpha=if(previous.isEnabled)1f else .45f
                next.isEnabled=pageIndex+1<document.pageCount;next.alpha=if(next.isEnabled)1f else .45f
            }
            previous.setOnClickListener{if(pageIndex>0){pageIndex--;draw()}}
            next.setOnClickListener{if(pageIndex+1<document.pageCount){pageIndex++;draw()}}
            draw()
        } catch (_:Exception) {
            status.text="The original PDF could not be opened. Return and reconnect to the desktop."
            footer.visibility=View.GONE
        }
    }
    override fun onSaveInstanceState(outState: Bundle) {outState.putInt("page",pageIndex);super.onSaveInstanceState(outState)}
    override fun onDestroy() {
        renderer?.close()
        bitmap?.recycle()
        super.onDestroy()
    }
}
