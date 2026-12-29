package com.counter.mobile.pilot

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.os.SystemClock
import com.facebook.react.ReactPackage
import com.facebook.react.bridge.BaseActivityEventListener
import com.facebook.react.common.LifecycleState
import com.facebook.react.bridge.LifecycleEventListener
import com.facebook.react.bridge.NativeModule
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.uimanager.ViewManager
import com.google.zxing.integration.android.IntentIntegrator
import java.io.IOException

import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

class PilotPackage : ReactPackage {
    override fun createNativeModules(context: ReactApplicationContext): List<NativeModule> =
        listOf(PilotModule(context))

    override fun createViewManagers(context: ReactApplicationContext): List<ViewManager<*, *>> =
        emptyList()
}

class PilotModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val worker = Executors.newSingleThreadExecutor()
    private val updatesWorker = Executors.newSingleThreadExecutor()
    private val wakeWorker = Executors.newSingleThreadExecutor()
    private val waiting = AtomicBoolean()
    private val updates = PilotUpdates(context)
    private val updateBusy = AtomicBoolean()
    private val busy = AtomicBoolean()
    private val ledger by lazy { PilotLedger(context) }
    private val link by lazy { PilotLink(context, ledger) }
    @Volatile private var connected = false
    private var connectionError: String? = null
    private var syncError: String? = null
    private var recoveryRejected = false
    private val nextRetry = AtomicLong()
    private var retryDelay = 5_000L
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    private var watchingNetwork = false
    private fun networkChanged() {
        nextRetry.set(0)
        if (context.lifecycleState == LifecycleState.RESUMED)
            context.getJSModule(com.facebook.react.modules.core.DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                .emit("CounterNetworkChanged", null)
    }

    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = networkChanged()
        override fun onLost(network: Network) = networkChanged()
        override fun onLinkPropertiesChanged(network: Network, properties: LinkProperties) = networkChanged()
    }

    @ReactMethod fun addListener(eventName: String) {}
    @ReactMethod fun removeListeners(count: Int) {}

    private fun watchNetwork() {
        if (watchingNetwork) return
        watchingNetwork = runCatching {
            connectivity.registerDefaultNetworkCallback(networkCallback)
            true
        }.getOrDefault(false)
    }

    private fun stopWatchingNetwork() {
        if (!watchingNetwork) return
        runCatching { connectivity.unregisterNetworkCallback(networkCallback) }
        watchingNetwork = false
    }
    private var scan: Promise? = null
    private var scanCompleted = false
    private var scannedCode: String? = null
    private var folderPicker: Promise? = null
    private val folderRequestCode = 4912
    private val recoveryRequestCode = 4913
    private data class RecoveryRequest(val create: Boolean, val password: CharArray, val promise: Promise)
    private var recoveryPicker: RecoveryRequest? = null

    private val camera = object : BaseActivityEventListener() {
        override fun onActivityResult(activity: Activity, requestCode: Int, resultCode: Int, data: Intent?) {
            if (requestCode == recoveryRequestCode) {
                val request = recoveryPicker ?: return
                recoveryPicker = null
                val uri = data?.data
                if (resultCode != Activity.RESULT_OK || uri == null) {
                    request.password.fill('\u0000')
                    busy.set(false)
                    request.promise.resolve(null)
                    return
                }
                worker.execute {
                    try {
                        val archive = PortableRecovery(context)
                        val resolver = context.contentResolver
                        var written: org.json.JSONObject? = null
                        if (request.create) {
                            checkNotNull(resolver.openOutputStream(uri, "w")).use { output ->
                                written = archive.write(ledger, request.password, output)
                            }
                        }
                        val checked = checkNotNull(resolver.openInputStream(uri)).use { input ->
                            archive.inspect(request.password, input)
                        }
                        written?.let {
                            check(it.getString("ledgerHash") == checked.getString("ledgerHash") &&
                                it.getLong("receipts") == checked.getLong("receipts") &&
                                it.getInt("originals") == checked.getInt("originals") &&
                                it.getString("stateHash") == checked.getString("stateHash"))
                            if (!ledger.productionMode) ledger.recordPortableUpdateRecovery(checked)
                        }
                        request.promise.resolve(checked.toString())
                    } catch (_: Exception) {
                        request.promise.reject("COUNTER_RECOVERY", "Recovery verification failed. Check the passphrase, available storage and file integrity. A failed copy is not a verified backup.")
                    } finally {
                        request.password.fill('\u0000')
                        busy.set(false)
                    }
                }
                return
            }
            if (requestCode == folderRequestCode) {
                val pending = folderPicker
                folderPicker = null
                if (resultCode != Activity.RESULT_OK || data?.data == null) {
                    pending?.resolve(null)
                    return
                }
                worker.execute {
                    try {
                        pending?.resolve(DocumentDestination(context, ledger.productionMode).set(data.data!!, data.flags).toString())
                    } catch (failure: Exception) {
                        pending?.reject("COUNTER_DOCUMENT_FOLDER", "Could not use this folder. Choose an accessible folder.")
                    }
                }
                return
            }
            val outcome = IntentIntegrator.parseActivityResult(requestCode, resultCode, data) ?: return
            scanCompleted = true
            scannedCode = outcome.contents
            if (context.lifecycleState == LifecycleState.RESUMED) deliverScan()
        }
    }

    init {
        context.addActivityEventListener(camera)
        context.addLifecycleEventListener(object : LifecycleEventListener {
            override fun onHostResume() {
                nextRetry.set(0)
                watchNetwork()
                deliverScan()
            }
            override fun onHostPause() = stopWatchingNetwork()
            override fun onHostDestroy() {
                stopWatchingNetwork()
                recoveryPicker?.let {
                    it.password.fill('\u0000')
                    it.promise.reject("COUNTER_RECOVERY", "The file picker closed. Try again.")
                    recoveryPicker = null
                    busy.set(false)
                }
            }
        })
        if (context.lifecycleState == LifecycleState.RESUMED) watchNetwork()
    }

    private fun deliverScan() {
        if (!scanCompleted) return
        val pending = scan
        val code = scannedCode
        scan = null
        scanCompleted = false
        scannedCode = null
        pending?.resolve(code)
    }

    override fun getName(): String = "CounterPilot"

    override fun getConstants(): Map<String, Any> = mapOf(
        "appVersion" to BuildConfig.VERSION_NAME,
        "versionCode" to BuildConfig.VERSION_CODE,
        "editionId" to BuildConfig.EDITION_ID,
        "brandName" to BuildConfig.BRAND_NAME,
        "editionLabel" to BuildConfig.EDITION_LABEL,
        "qrScheme" to BuildConfig.QR_SCHEME,
        "allowStandaloneProfile" to BuildConfig.ALLOW_STANDALONE_PROFILE,
        "previewMode" to (BuildConfig.DEBUG && context.packageName.endsWith(".preview")),
    )

    @ReactMethod
    fun documentFolder(promise: Promise) {
        worker.execute { promise.resolve(DocumentDestination(context, ledger.productionMode).describe().toString()) }
    }

    @ReactMethod
    fun chooseDocumentFolder(promise: Promise) {
        val activity = context.currentActivity
        if (activity == null || folderPicker != null) {
            promise.reject("COUNTER_DOCUMENT_FOLDER", "The folder picker is unavailable.")
            return
        }
        activity.runOnUiThread {
            try {
                folderPicker = promise
                activity.startActivityForResult(DocumentDestination(context, ledger.productionMode).picker(), folderRequestCode)
            } catch (_: Exception) {
                folderPicker = null
                promise.reject("COUNTER_DOCUMENT_FOLDER", "The Android folder picker could not open.")
            }
        }
    }

    @ReactMethod
    fun resetDocumentFolder(promise: Promise) {
        worker.execute {
            try {
                promise.resolve(DocumentDestination(context, ledger.productionMode).reset().toString())
            } catch (_: Exception) {
                promise.reject("COUNTER_DOCUMENT_FOLDER", "Could not reset the export folder.")
            }
        }
    }

    @ReactMethod
    fun recoveryFile(create: Boolean, password: String, promise: Promise) {
        val activity = context.currentActivity
        if (activity == null || password.length !in 12..128 || !busy.compareAndSet(false, true)) {
            promise.reject("COUNTER_RECOVERY", "Use a passphrase of at least 12 characters and wait for the current operation.")
            return
        }
        activity.runOnUiThread {
            val request = RecoveryRequest(create, password.toCharArray(), promise)
            try {
                recoveryPicker = request
                val intent = Intent(if (create) Intent.ACTION_CREATE_DOCUMENT else Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = if (create) "application/octet-stream" else "*/*"
                    if (create) putExtra(Intent.EXTRA_TITLE, "COUNTER-037-recovery-" + java.time.LocalDate.now() +
                        "-" + java.util.UUID.randomUUID().toString().take(8) + ".counterbackup")
                }
                activity.startActivityForResult(intent, recoveryRequestCode)
            } catch (_: Exception) {
                recoveryPicker = null
                request.password.fill('\u0000')
                busy.set(false)
                promise.reject("COUNTER_RECOVERY", "The Android file picker could not open.")
            }
        }
    }

    @ReactMethod
    fun scanQr(promise: Promise) {
        val activity = context.currentActivity
        if (activity == null || scan != null) {
            promise.reject("COUNTER_PILOT", "The scanner is unavailable.")
            return
        }
        activity.runOnUiThread {
            scan = promise
            IntentIntegrator(activity).setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
                .setPrompt("Scan the QR code shown on the trusted laptop")
                .setBeepEnabled(false).setBarcodeImageEnabled(false).initiateScan()
        }
    }

    @ReactMethod
    fun pair(data: String, promise: Promise) = run(promise) {
        check(!BuildConfig.DEBUG || !context.packageName.endsWith(".preview")) { "The preview uses isolated synthetic data. Pairing is unavailable." }
        link.pair(data)
        synchronize("", reportFailure = true)
    }

    @ReactMethod
    fun sync(address: String, promise: Promise) = run(promise) {
        if (address.isNotBlank() || SystemClock.elapsedRealtime() >= nextRetry.get())
            synchronize(address, reportFailure = address.isNotBlank())
    }

    @ReactMethod
    fun syncNow(promise: Promise) = run(promise) {
        synchronize("", reportFailure = true)
    }

    @ReactMethod
    fun handover(target: String, promise: Promise) = run(promise) {
        ledger.requestHandover(target)
        if (target.isNotEmpty()) synchronize("", reportFailure = true)
    }

    @ReactMethod
    fun waitForChange(promise: Promise) {
        if (!waiting.compareAndSet(false,true)) { promise.resolve(false); return }
        worker.execute {
            val enrollment = runCatching { ledger.enrollment()?.takeIf { it.ready } }.getOrNull()
            if (enrollment == null || !connected || syncError != null || SystemClock.elapsedRealtime() < nextRetry.get() || context.lifecycleState != LifecycleState.RESUMED) {
                waiting.set(false); promise.resolve(false); return@execute
            }
            wakeWorker.execute {
                try { promise.resolve(link.waitForChange(enrollment)) }
                catch (_: Exception) { promise.resolve(false) }
                finally { waiting.set(false) }
            }
        }
    }

    @ReactMethod
    fun syncAfterCommit(promise: Promise) = run(promise) {
        if (ledger.enrollment()?.ready == true) synchronize("")
    }

    @ReactMethod
    fun issue(promise: Promise) = run(promise) {
        ledger.issueLocal()
    }

    @ReactMethod
    fun nextDraft(promise: Promise) = run(promise) {
        ledger.clearLocal()
    }

    @ReactMethod
    fun catalog(kind: String, raw: String, id: String?, revision: String?, archive: String?, promise: Promise) = run(promise) {
        ledger.queueCatalog(kind, raw, id, revision, archive?.toBooleanStrict())
    }

    @ReactMethod
    fun resumeBill(id: String, promise: Promise) = run(promise) { ledger.resumeBill(id) }

    @ReactMethod
    fun confirmStandaloneClock(date: String, promise: Promise) = run(promise) { ledger.confirmStandaloneClock(date) }

    @ReactMethod
    fun resolveCatalogConflict(op: String, revision: String, keepPhone: Boolean, promise: Promise) = run(promise) {
        synchronize("", reportFailure = true)
        ledger.resolveCatalogConflict(op, revision, keepPhone)
        synchronize("")
    }

    @ReactMethod
    fun newBill(promise: Promise) = run(promise) { ledger.freshBill() }

    @ReactMethod
    fun deleteDraft(id: String, promise: Promise) = run(promise) { ledger.deleteDraft(id) }

    private fun emitIssueProgress(stage: String) {
        if (context.hasActiveReactInstance()) {
            context.getJSModule(com.facebook.react.modules.core.DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                .emit("CounterIssueProgress", stage)
        }
    }

    @ReactMethod
    fun saveBill(data: String, promise: Promise) {
        worker.execute {
            try { ledger.saveBill(data); promise.resolve(null) }
            catch (error: Exception) { promise.reject("COUNTER_DRAFT", "The draft could not be saved.") }
        }
    }

    @ReactMethod
    fun previewBill(data: String, promise: Promise) {
        worker.execute {
            try {
                val bill = ledger.previewBill(org.json.JSONObject(data))
                promise.resolve(org.json.JSONObject().put("result", bill.result).put("words", bill.words).toString())
            } catch (error: Exception) { promise.reject("COUNTER_BILL", error.message ?: "Check the invoice fields.") }
        }
    }

    @ReactMethod
    fun issueBill(data: String, promise: Promise) = run(promise) {
        val raw = org.json.JSONObject(data)
        ledger.saveBill(data)
        ledger.previewBill(raw)
        val invoiceId = raw.getString("id")
        val existingStatus = ledger.status()
        val alreadyIssued = ledger.hasInvoice(invoiceId)
        if (!alreadyIssued && !existingStatus.optBoolean("ready") &&
            existingStatus.optBoolean("paired") &&
            existingStatus.optString("authorityHolder") == "desktop" &&
            existingStatus.optInt("conflictCount", 0) == 0 &&
            !existingStatus.optBoolean("recoveryRestriction", false) &&
            !existingStatus.optBoolean("confirmDateRequired", false) &&
            existingStatus.optBoolean("profileConfigured", false) &&
            existingStatus.optBoolean("billing", false)
        ) {
            if (!networkAvailable()) {
                throw DesktopLinkIssue("Windows currently holds the shared invoice series. Connect to Windows to transfer billing to this phone. Your draft is saved.")
            }
            emitIssueProgress("Requesting billing authority…")
            ledger.requestHandover("phone")
            try {
                synchronize("", reportFailure = true)
            } catch (failure: DesktopUnavailable) {
                // The signed grant can be committed before a later transport failure. Re-read
                // the protected ledger; only a locally valid grant permits offline issuance.
                if (!ledger.status().optBoolean("ready")) {
                    runCatching { ledger.requestHandover("") }
                    throw DesktopLinkIssue("Windows currently holds the shared invoice series. Reconnect to transfer billing to this phone. Your draft is saved.")
                }
            } catch (failure: Exception) {
                runCatching { ledger.requestHandover("") }
                throw failure
            }
            val refreshed = ledger.status()
            if (!refreshed.optBoolean("ready")) {
                runCatching { if (refreshed.optString("authorityHolder") == "desktop") ledger.requestHandover("") }
                error(refreshed.optString("reason").ifBlank {
                    "Windows holds active billing authority. Reconnect Desktop Link and retry."
                })
            }
        }
        emitIssueProgress("Finalizing invoice…")
        val committed = ledger.issueBill(raw, "phone")
        emitIssueProgress("Creating original PDF…")
        // A document error must leave the committed invoice visible and retryable.
        runCatching { Originals(context, ledger.productionMode).local(committed, ledger) }
        // Return the local committed record first. Foreground polling or syncAfterCommit
        // uploads pending receipts and documents independently of invoice finalization.
        nextRetry.set(0)
    }

    @ReactMethod
    fun activateProduction(confirmed: Boolean, promise: Promise) = run(promise) {
        ledger.activateProduction(confirmed)
    }

    @ReactMethod
    fun activateStandalone(promise: Promise) = run(promise) {
        ledger.activateStandalone()
    }

    @ReactMethod
    fun saveProfile(data: String, promise: Promise) = run(promise) {
        ledger.saveStandaloneProfile(data)
    }

    @ReactMethod
    fun setReadableCustomerNames(enabled: Boolean, promise: Promise) = run(promise) {
        ledger.setReadableCustomerNames(enabled)
    }

    @ReactMethod
    fun systemBars(dark: Boolean) {
        val activity=context.currentActivity as? MainActivity ?: return
        activity.runOnUiThread { activity.applySystemBars(dark) }
    }

    @ReactMethod
    fun appearance(mode: String, promise: Promise) = run(promise) { ledger.saveAppearance(mode) }

    @ReactMethod
    fun saveNumbering(data: String, promise: Promise) = run(promise) {
        ledger.saveNumbering(data)
        if (ledger.enrollment()?.ready == true) synchronize("")
    }

    @ReactMethod
    fun catalogRecord(kind: String, id: String, promise: Promise) {
        worker.execute {
            try { promise.resolve(ledger.catalogRecord(kind,id)) }
            catch (failure: Exception) { promise.reject("COUNTER_QUERY", "The library record could not be loaded.") }
        }
    }

    @ReactMethod
    fun page(kind: String, query: String, offset: Int, year: Int, month: String?, promise: Promise) {
        worker.execute {
            try { promise.resolve(ledger.page(kind, query, offset, year.takeIf { it > 0 }, month).toString()) }
            catch (failure: Exception) { promise.reject("COUNTER_QUERY", "The library page could not be loaded.") }
        }
    }

    @ReactMethod
    fun pickDate(value: String, promise: Promise) {
        val activity = context.currentActivity ?: run {
            promise.reject("COUNTER_DATE", "Open Billing Studio to choose a date.")
            return
        }
        activity.runOnUiThread {
            val date = runCatching { java.time.LocalDate.parse(value) }.getOrElse { java.time.LocalDate.now(india) }
            val dialog = android.app.DatePickerDialog(activity, { _, year, month, day ->
                promise.resolve(java.time.LocalDate.of(year,month+1,day).toString())
            }, date.year, date.monthValue-1, date.dayOfMonth)
            dialog.setOnCancelListener { promise.resolve(null) }
            dialog.show()
        }
    }

    @ReactMethod
    fun openPublicReleases(promise: Promise) {
        val activity = context.currentActivity
        if (BuildConfig.EDITION_ID != "public" || activity == null) {
            promise.reject("COUNTER_UPDATE", "The public release page is unavailable.")
            return
        }
        activity.runOnUiThread {
            try {
                activity.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(PublicGitHub.PAGE)))
                promise.resolve(null)
            } catch (_: Exception) {
                promise.reject("COUNTER_UPDATE", "Could not open the official release page.")
            }
        }
    }

    @ReactMethod
    fun updateConfigured(promise: Promise) {
        promise.resolve(updates.configured())
    }

    @ReactMethod
    fun pdfThumbnail(id: String, promise: Promise) {
        worker.execute {
            try {
                val originals = Originals(context, ledger.productionMode)
                val receipt = ledger.documentReceipt(id)
                val file = originals.verified(id) ?: if (connected && receipt.optString("originalSource") != "android-v1") {
                    link.fetchOriginal(id).let { (data, digest) -> originals.save(id,data,digest) }
                } else null
                if (file == null) { promise.resolve(null); return@execute }
                promise.resolve(originals.thumbnail(file).toString())
            } catch (_: Exception) { promise.resolve(null) }
        }
    }

    @ReactMethod
    fun updateCheck(access: String, download: Boolean, promise: Promise) {
        if (!updateBusy.compareAndSet(false, true)) {
            promise.reject("COUNTER_UPDATE", "An update check is already running.")
            return
        }
        updatesWorker.execute {
            try {
                val result = updates.check(access, download)
                if (result.optString("state") == "available") runCatching { notifyUpdate(result.getString("latest")) }
                promise.resolve(result.toString())
            }
            catch (failure: IllegalStateException) { promise.reject("COUNTER_UPDATE", failure.message ?: "Update verification failed.") }
            catch (_: Exception) { promise.reject("COUNTER_UPDATE", "Could not verify the update. Check your connection and retry.") }
            finally { updateBusy.set(false) }
        }
    }

    private fun notifyUpdate(version: String) {
        val manager=context.getSystemService(android.app.NotificationManager::class.java)
        if (!manager.areNotificationsEnabled() ||
            context.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=android.content.pm.PackageManager.PERMISSION_GRANTED) return
        val prefs=context.getSharedPreferences("update-notices", Context.MODE_PRIVATE)
        if (prefs.getString("last-version", "") == version) return
        val channel=BuildConfig.NOTIFY_CHANNEL_ID + ".updates"
        manager.createNotificationChannel(android.app.NotificationChannel(channel, "Software updates", android.app.NotificationManager.IMPORTANCE_DEFAULT))
        val intent=Intent(context, MainActivity::class.java).putExtra("counter-open-updates", true)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val open=android.app.PendingIntent.getActivity(context, 5037, intent,
            android.app.PendingIntent.FLAG_IMMUTABLE or android.app.PendingIntent.FLAG_UPDATE_CURRENT)
        val notification=android.app.Notification.Builder(context, channel)
            .setSmallIcon(android.R.drawable.stat_sys_download).setContentTitle("Update available")
            .setContentText(BuildConfig.BRAND_NAME + " " + version).setContentIntent(open).setAutoCancel(true).build()
        manager.notify(5037, notification)
        prefs.edit().putString("last-version", version).apply()
    }

    @ReactMethod
    fun consumeUpdateIntent(promise: Promise) {
        val intent=context.currentActivity?.intent
        val open=intent?.getBooleanExtra("counter-open-updates",false) == true
        if(open)intent?.removeExtra("counter-open-updates")
        promise.resolve(open)
    }

    @ReactMethod
    fun updateProgress(promise: Promise) { promise.resolve(updates.progress.toDouble()) }

    @ReactMethod
    fun updateInstall(promise: Promise) = run(promise) {
        check(!updateBusy.get()) { "Wait for the update download to finish." }
        val activity = context.currentActivity ?: error("Open " + BuildConfig.BRAND_NAME + " to install.")
        if(ledger.enrollment()?.ready == true) link.sync(updateRecovery = true)
        ledger.requireUpdateRecovery()
        updates.install(activity)
    }

    @ReactMethod
    fun diagnostics(promise: Promise) {
        worker.execute {
            try {
                val state = ledger.status()
                promise.resolve(org.json.JSONObject().put("version", BuildConfig.VERSION_NAME)
                    .put("os", "Android").put("apiLevel", android.os.Build.VERSION.SDK_INT)
                    .put("schema", 3).put("protocol", 2).put("connected", connected)
                    .put("paired", state.optBoolean("paired")).put("pending", state.optLong("pending"))
                    .put("catalogPending", state.optInt("catalogPending")).toString(2))
            } catch (_: Exception) { promise.reject("COUNTER_DIAGNOSTICS", "The diagnostic report could not be prepared.") }
        }
    }

    @ReactMethod
    fun status(promise: Promise) = run(promise) {}

    @Volatile private var lastDownload: DownloadedPdf? = null

    @ReactMethod
    fun downloadPermissionNeeded(promise: Promise) {
        val prefs=context.getSharedPreferences("download-notifications",Context.MODE_PRIVATE)
        val needs=context.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=android.content.pm.PackageManager.PERMISSION_GRANTED &&
            !prefs.getBoolean("asked",false)
        if(needs) prefs.edit().putBoolean("asked",true).apply()
        promise.resolve(needs)
    }

    @ReactMethod
    fun notifyLastDownload(promise: Promise) {
        try { lastDownload?.let{Originals(context, ledger.productionMode).notifyDownload(it)};promise.resolve(null) }
        catch (_:Exception) {promise.resolve(null)}
    }

    @ReactMethod
    fun downloadedPdf(share:Boolean,promise:Promise) = run(promise) {
        val activity=context.currentActivity ?: error("Open " + BuildConfig.BRAND_NAME + " to continue.")
        Originals(context, ledger.productionMode).openDownload(activity,checkNotNull(lastDownload){"Download the original PDF first."},share)
    }

    @ReactMethod
    fun pdf(id: String, action: String, promise: Promise) = run(promise, {lastDownload?.takeIf { action=="download" && it.id==id }?.json()}) {
        val activity = context.currentActivity ?: error("Open " + BuildConfig.BRAND_NAME + " to continue.")
        val originals = Originals(context, ledger.productionMode)
        val receipt = ledger.documentReceipt(id)
        val file = if (receipt.optString("originalSource") == "android-v1") originals.local(receipt, ledger)
        else originals.verified(id) ?: link.fetchOriginal(id).let { (data, digest) -> originals.save(id, data, digest) }
        val appearance = ledger.status().optString("appearance")
        val dark = appearance == "dark" || (appearance == "system" &&
            context.resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK ==
            android.content.res.Configuration.UI_MODE_NIGHT_YES)
        if(action=="download")lastDownload=null
        val downloaded=try {
            originals.action(activity, id, file, action, receipt, ledger.readableCustomerNames(), dark)
        } catch (failure: IOException) {
            if (action != "download") throw failure
            error("PDF export failed. Check available storage and the selected folder; the original remains saved.")
        } catch (failure: SecurityException) {
            if (action != "download") throw failure
            error("PDF export folder permission has expired. Choose a folder again in Documents and Storage.")
        }
        if(downloaded!=null) {
            lastDownload=downloaded
            runCatching { originals.notifyDownload(downloaded) }
        }
    }

    private fun synchronize(address: String, reportFailure: Boolean = false) {
        connected = false
        connectionError = null
        syncError = null
        recoveryRejected = false
        // Standalone users have no desktop session to synchronize.
        if (ledger.enrollment()?.ready != true) {
            if (reportFailure && address.isNotBlank()) throw DesktopLinkIssue("Pair with a desktop before entering its address.")
            return
        }
        if (BuildConfig.DEBUG && context.packageName.endsWith(".preview")) {
            if (reportFailure) throw DesktopLinkIssue("Preview is offline. Synthetic records remain available.")
            return
        }
        val before = link.authenticatedExchanges
        try {
            link.sync(address)
            connected = true
        } catch (rejected: WitnessRejected) {
            recoveryRejected = true
            syncError = "The trusted desktop rejected the ledger checkpoint."
            if (reportFailure) throw rejected
        } catch (issue: DesktopLinkIssue) {
            connectionError = issue.message
            if (reportFailure) throw issue
        } catch (unavailable: IOException) {
            connected = link.authenticatedExchanges > before
            if (connected) syncError = "The authenticated exchange was interrupted. Pending records remain saved."
            if (reportFailure) throw DesktopUnavailable(
                if (connected) "Synchronization was interrupted. Pending changes remain saved."
                else "The paired desktop is offline or unreachable. Pending changes remain saved."
            )
        } catch (blocked: IllegalStateException) {
            connected = link.authenticatedExchanges > before
            syncError = "The exchange requires review. Financial safeguards remain active."
            if (reportFailure) throw blocked
        } catch (denied: SecurityException) {
            connectionError = "Check Local network permissions in Android Settings."
            if (reportFailure) throw denied
        } finally {
            retryDelay = if (connected && syncError == null) 5_000L else (retryDelay * 2).coerceAtMost(30_000L)
            nextRetry.set(if (connected && syncError == null) 0 else SystemClock.elapsedRealtime() + retryDelay)
        }
    }

    private fun networkAvailable(): Boolean = connected || runCatching {
        java.net.NetworkInterface.getNetworkInterfaces().toList().any { network ->
            network.isUp && !network.isLoopback && network.inetAddresses.toList().any {
                it is java.net.Inet4Address && it.isSiteLocalAddress
            }
        }
    }.getOrDefault(false)

    private fun run(promise: Promise, download: (() -> org.json.JSONObject?)? = null, action: () -> Unit) {
        if (!busy.compareAndSet(false, true)) {
            promise.reject("COUNTER_BUSY", "A device operation is already running.")
            return
        }
        worker.execute {
            try {
                check(context.lifecycleState == LifecycleState.RESUMED) { "Reopen " + BuildConfig.BRAND_NAME + " to continue." }
                action()
                val result=ledger.status().put("connected",connected).put("appVersion", BuildConfig.VERSION_NAME)
                    .put("networkAvailable", networkAvailable())
                connectionError?.let { result.put("connectionError", it) }
                syncError?.let { result.put("syncError", it) }
                if (recoveryRejected) result.put("recoveryRestriction", true)
                download?.invoke()?.let{result.put("download",it)}
                promise.resolve(result.toString())
            } catch (failure: IllegalArgumentException) {
                promise.reject("COUNTER_PILOT", failure.message ?: "Invalid pilot request.")
            } catch (failure: IllegalStateException) {
                promise.reject("COUNTER_PILOT", failure.message ?: "Authority needs attention.")
            } catch (failure: WitnessRejected) {
                promise.reject("COUNTER_PILOT", failure.message)
            } catch (issue: DesktopLinkIssue) {
                promise.reject("COUNTER_CONNECTION", issue.message)
            } catch (issue: DesktopUnavailable) {
                promise.reject("COUNTER_CONNECTION", issue.message)
            } catch (failure: SecurityException) {
                promise.reject("COUNTER_CONNECTION", "Check Local network and Camera permissions for " + BuildConfig.BRAND_NAME + " in Android Settings.")
            } catch (_: Exception) {
                promise.reject("COUNTER_PILOT", "The operation did not complete. Check the connection.")
            } finally {
                busy.set(false)
            }
        }
    }
}
