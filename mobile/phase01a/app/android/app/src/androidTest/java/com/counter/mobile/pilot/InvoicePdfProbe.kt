package com.counter.mobile.pilot

import android.app.Activity
import android.app.Instrumentation
import android.os.Bundle
import android.os.SystemClock
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID
import java.security.KeyStore
import java.io.File

/** Test APK only. Renders explicit synthetic snapshots without opening any ledger. */
class InvoicePdfProbe : Instrumentation() {
    private var lifecycle = false
    private var standalone = false
    private var production = false
    override fun onCreate(arguments: Bundle?) {
        lifecycle = arguments?.getString("case") == "draft-lifecycle"
        standalone = arguments?.getString("case") == "standalone-qualification"
        production = arguments?.getString("case") == "production-qualification"
        super.onCreate(arguments)
        start()
    }

    override fun onStart() {
        val report = Bundle()
        try {
            if (production) {
                productionQualification()
                report.putString("stream", "\nPASS: isolated reviewed production activation, numbering floor, HSN/rate denial, idempotent issue, environment isolation, original PDF recipient designation and no test watermark. No live approval configured.\n")
                finish(Activity.RESULT_OK, report)
                return
            }
            if (standalone) {
                publicReleaseQualification()
                standaloneQualification()
                report.putString("stream", "\nPASS: standalone profile, local catalogs, archived filtering, multiple saved drafts, first issue, retry, restore, application restart, reboot confirmation, same-boot clock rejection, FY rollover, encrypted recovery inspection, wrong passphrase and corruption rejection.\n")
                finish(Activity.RESULT_OK, report)
                return
            }
            if (lifecycle) {
                draftLifecycle()
                report.putString("stream", "\nPASS: failed draft retained; committed draft replaced; unrelated draft preserved; replay and PDF recovery do not allocate; restart persists replacement.\n")
                finish(Activity.RESULT_OK, report)
                return
            }
            val fixtures = context.assets.open("phase02b-fixtures.json").bufferedReader().use { JSONArray(it.readText()) }
            val output = checkNotNull(targetContext.getExternalFilesDir("phase02b-parity"))
            val renderer = InvoicePdf(targetContext)
            val measurements = mutableListOf<String>()
            for (i in 0 until fixtures.length()) {
                val fixture = fixtures.getJSONObject(i)
                val name = fixture.getString("name")
                check(Regex("[a-z0-9-]+").matches(name))
                val start = SystemClock.elapsedRealtimeNanos()
                val pdf = renderer.render(fixture.getJSONObject("receipt"))
                val ms = (SystemClock.elapsedRealtimeNanos() - start) / 1_000_000.0
                File(output, "$name.pdf").writeBytes(pdf)
                measurements.add("$name: $ms ms, ${pdf.size} bytes")
            }
            report.putString("stream", "\n" + measurements.joinToString("\n") + "\n")
            finish(Activity.RESULT_OK, report)
        } catch (error: Exception) {
            report.putString("stream", "\n" + error.stackTraceToString())
            finish(Activity.RESULT_CANCELED, report)
        }
    }

    private fun productionQualification() {
        check(ProductionScope.configured() == null) { "The test must never use an actual business approval." }
        val namespace = "counter-mobile-production-fixture-" + UUID.randomUUID()
        val database = "$namespace.db"
        var clock = Reading(Instant.parse("2027-04-01T12:00:00Z").toEpochMilli(), 8_000, 1)
        val approval = JSONObject().put("edition", BuildConfig.EDITION_ID).put("operatingModel","standalone")
            .put("gstin","37AAAAA0000A1Z0").put("state","37").put("revision","synthetic-qualification")
            .put("firstYear",2027).put("firstOrdinal",45).put("firstNumber","045")
            .put("goods",JSONObject().put("9506",18))
        check(runCatching { ProductionScope.reviewed(JSONObject(approval.toString()).put("goods",JSONObject().put("9506",12))) }.isFailure)
        val scope=ProductionScope.reviewed(approval)
        val profile=BillRules.emptyProfile(true).put("name","Synthetic approved shop")
            .put("gstin","37AAAAA0000A1Z0").put("address","Example road").put("state","37")
        val product=JSONObject().put("description","Synthetic ball").put("hsn","9506")
            .put("quantity","1").put("unit","Nos").put("price","118").put("list_price","118").put("rate",18)
        var originalId: String? = null
        val passphrase="synthetic production recovery only".toCharArray()
        try {
            PilotLedger(targetContext,{clock},PilotKeys(namespace),database,scope).use { ledger ->
                check(ledger.status().getBoolean("production"))
                ledger.activateStandalone()
                ledger.saveStandaloneProfile(profile.toString())
                check(!ledger.status().getBoolean("ready"))
                val draft=ledger.newBill().put("party",JSONObject().put("name","Synthetic customer"))
                    .put("items",JSONArray().put(product)).put("transaction","ordinary-domestic-goods")
                check(runCatching { ledger.issueBill(draft,"phone") }.isFailure)
                check(runCatching { ledger.activateProduction(true) }.isFailure)
                ledger.saveNumbering(defaultNumberingConfig(2027).put("initial","45").put("confirmed",true).toString())
                check(runCatching { ledger.activateProduction(false) }.isFailure)
                ledger.activateProduction(true)
                check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="045")
                check(runCatching { ledger.beginEnrollment(Endpoint("192.168.1.2",3037,"1".repeat(64))) }.isFailure)
                val bad=JSONObject(draft.toString()).put("id",UUID.randomUUID().toString())
                bad.getJSONArray("items").getJSONObject(0).put("rate",5)
                check(runCatching { ledger.issueBill(bad,"phone") }.isFailure)
                val unconfirmed=JSONObject(draft.toString()).put("id",UUID.randomUUID().toString())
                unconfirmed.remove("transaction")
                check(runCatching { ledger.issueBill(unconfirmed,"phone") }.isFailure)
                ledger.saveBill(draft.toString())
                val issued=ledger.issueBill(draft,"phone")
                originalId=issued.getString("id")
                check(!issued.getBoolean("synthetic") && issued.getString("number")=="045" &&
                    issued.getString("templateVersion")==BillRules.PRODUCTION_TEMPLATE)
                check(ledger.issueBill(draft,"phone").toString()==issued.toString() &&
                    ledger.status().getString("next")=="046")
                check(runCatching { InvoicePdf(targetContext).render(issued) }.isFailure)
                val original=Originals(targetContext,true).local(issued,ledger)
                check(Originals(targetContext).verified(originalId!!)==null)
                android.graphics.pdf.PdfRenderer(android.os.ParcelFileDescriptor.open(original,
                    android.os.ParcelFileDescriptor.MODE_READ_ONLY)).use { renderer ->
                    check(renderer.pageCount==1)
                    renderer.openPage(0).use { page ->
                        check(page.width in 590..600 && page.height in 835..850)
                        if(android.os.Build.VERSION.SDK_INT>=35) {
                            val text=page.textContents.joinToString(" ") { it.text }
                            check(text.contains("ORIGINAL FOR RECIPIENT") && text.contains("TAX INVOICE") &&
                                !text.contains("TEST DOCUMENT") && !text.contains("NOT FOR BUSINESS USE")) {
                                "Production document designation or marking differs."
                            }
                        }
                    }
                }
                val backup=java.io.ByteArrayOutputStream()
                val recovery=PortableRecovery(targetContext)
                val saved=recovery.write(ledger,passphrase,backup)
                check(saved.getString("environment")=="production" &&
                    recovery.inspect(passphrase,backup.toByteArray().inputStream()).toString()==saved.toString())
                val nextYear=Instant.parse("2028-04-01T12:00:00Z").toEpochMilli()
                clock=Reading(nextYear,clock.uptime+nextYear-clock.utc,clock.boot)
                check(ledger.status().getString("next")=="001")
                val newYearDraft=ledger.newBill().put("party",JSONObject().put("name","Synthetic customer"))
                    .put("items",JSONArray().put(product)).put("transaction","ordinary-domestic-goods")
                check(ledger.issueBill(newYearDraft,"phone").getString("number")=="001")
                check(ledger.status().getString("next")=="002")
            }
            val changedScope=ProductionScope.reviewed(JSONObject(approval.toString()).put("goods",JSONObject().put("9506",5)))
            PilotLedger(targetContext,{clock},PilotKeys(namespace),database,changedScope).use { ledger ->
                check(!ledger.status().getBoolean("ready")) { "Changed policy must require new activation." }
            }
            check(runCatching {
                PilotLedger(targetContext,{clock},PilotKeys(namespace),database).use { it.status() }
            }.isFailure) { "A candidate must not open a production ledger." }
        } finally {
            passphrase.fill('\u0000')
            originalId?.let { id ->
                File(targetContext.filesDir,"production-originals/$id.pdf").delete()
                File(targetContext.filesDir,"production-originals/$id.sha256").delete()
            }
            targetContext.deleteDatabase(database)
            val store=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            store.aliases().toList().filter { it.startsWith(namespace+"-") }.forEach(store::deleteEntry)
        }
    }

    private fun publicReleaseQualification() {
        val url=PublicGitHub.PAGE+"/download/v1.0.0/COUNTER-037-1.0.0.apk"
        val asset=JSONObject().put("name","COUNTER-037-1.0.0.apk")
            .put("size",1024).put("digest","sha256:"+"a".repeat(64)).put("browser_download_url",url)
        val release=JSONObject().put("tag_name","v1.0.0").put("draft",false).put("prerelease",false)
            .put("assets",JSONArray().put(asset))
        check(PublicGitHub.parse(release).apk.url==url)
        check(runCatching { PublicGitHub.parse(JSONObject(release.toString()).put("prerelease",true)) }.isFailure)
        check(runCatching { PublicGitHub.parse(JSONObject(release.toString()).put("assets",JSONArray().put(asset).put(asset))) }.isFailure)
        asset.put("browser_download_url","https://example.invalid/file.apk")
        check(runCatching { PublicGitHub.parse(release) }.isFailure)
    }

    private fun standaloneQualification() {
        check(BuildConfig.EDITION_ID == "public")
        val namespace = "counter-phase06-fixture-" + UUID.randomUUID()
        val database = "$namespace.db"
        var clock = Reading(Instant.parse("2027-03-31T18:28:00Z").toEpochMilli(), 8_000, 1)
        fun open() = PilotLedger(targetContext, { clock }, PilotKeys(namespace), database)
        val profile = BillRules.emptyProfile().put("name","Synthetic shop").put("gstin","37AAAAA0000A1Z0")
            .put("address","Example road").put("state","37")
        val product = JSONObject().put("description","Example ball").put("hsn","9506")
            .put("quantity","1").put("unit","Nos").put("price","118").put("list_price","118").put("rate",18)
        fun bill(ledger: PilotLedger, customer: String) = ledger.newBill()
            .put("party",JSONObject().put("name",customer)).put("items",JSONArray().put(product))
        var fixtureOriginal: String? = null
        try {
            open().use { ledger ->
                val firstEndpoint=Endpoint("192.168.1.2",3037,"1".repeat(64))
                ledger.beginEnrollment(firstEndpoint)
                check(!ledger.status().getBoolean("ready"))
                ledger.restoreRejectedInitialEnrollment(firstEndpoint)
                check(ledger.status().getBoolean("setupRequired"))
                ledger.activateStandalone()
                check(!ledger.status().getBoolean("ready"))
                ledger.saveStandaloneProfile(profile.toString())
                check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="001")
                val retained=bill(ledger,"Pairing draft")
                ledger.saveBill(retained.toString())
                val rejectedEndpoint=Endpoint("192.168.1.2",3037,"1".repeat(64))
                ledger.beginEnrollment(rejectedEndpoint)
                check(!ledger.status().getBoolean("ready"))
                check(runCatching { ledger.restoreRejectedInitialEnrollment(Endpoint("192.168.1.3",3037,"2".repeat(64))) }.isFailure)
                ledger.restoreRejectedInitialEnrollment(rejectedEndpoint)
                check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="001")
                check(ledger.status().getJSONObject("draft").getString("id")==retained.getString("id"))
                ledger.deleteDraft(retained.getString("id"))
                ledger.queueCatalog("products",product.toString(),null,null)
                val row=ledger.page("products","Example",0,null,"active").getJSONArray("rows").getJSONObject(0)
                ledger.queueCatalog("products",product.toString(),row.getString("id"),row.getString("revision"),true)
                check(ledger.page("products","",0,null,"active").getJSONArray("rows").length()==0)
                val archived=ledger.page("products","",0,null,"archived").getJSONArray("rows").getJSONObject(0)
                check(archived.getBoolean("archived"))
                ledger.queueCatalog("products",product.toString(),archived.getString("id"),archived.getString("revision"),false)
                check(ledger.page("products","",0,null,"active").getJSONArray("rows").length()==1)
                ledger.queueCatalog("customers",JSONObject().put("name","Example customer").toString(),null,null)
                check(ledger.page("customers","example",0,null,"active").getJSONArray("rows").length()==1)
                val spare=bill(ledger,"Retained draft")
                ledger.saveBill(spare.toString())
                val issuing=bill(ledger,"Issuing draft")
                ledger.saveBill(issuing.toString())
                check(ledger.page("drafts","",0,null,null).getJSONArray("rows").length()==2)
                ledger.resumeBill(spare.getString("id"))
                check(ledger.status().getJSONObject("draft").getString("id")==spare.getString("id"))
                ledger.resumeBill(issuing.getString("id"))
                val issued=ledger.issueBill(issuing,"phone")
                check(issued.getString("number")=="001")
                check(ledger.issueBill(issuing,"phone").toString()==issued.toString())
                fixtureOriginal=issued.getString("id")
                val recovery=PortableRecovery(targetContext)
                val passphrase="synthetic recovery fixture only".toCharArray()
                val wrong="different test passphrase".toCharArray()
                val backup=java.io.ByteArrayOutputStream()
                try {
                    val written=recovery.write(ledger,passphrase,backup)
                    val bytes=backup.toByteArray()
                    val inspected=recovery.inspect(passphrase,bytes.inputStream())
                    check(written.toString()==inspected.toString() && inspected.getLong("receipts")==1L &&
                        inspected.getInt("originals")==1 && !inspected.getBoolean("authorityRestored"))
                    check(runCatching { recovery.inspect(wrong,bytes.inputStream()) }.isFailure)
                    check(runCatching { recovery.inspect(passphrase,bytes.copyOf(bytes.size-7).inputStream()) }.isFailure)
                    val damaged=bytes.clone().also { it[it.size/2]=(it[it.size/2].toInt() xor 1).toByte() }
                    check(runCatching { recovery.inspect(passphrase,damaged.inputStream()) }.isFailure)
                    check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="002")
                    check(runCatching { ledger.requireUpdateRecovery() }.isFailure)
                    ledger.recordPortableUpdateRecovery(inspected)
                    ledger.requireUpdateRecovery()
                    ledger.queueCatalog("customers",JSONObject().put("name","New recovery fixture customer").toString(),null,null)
                    check(runCatching { ledger.requireUpdateRecovery() }.isFailure)
                } finally { passphrase.fill('\u0000'); wrong.fill('\u0000') }
                check(ledger.page("drafts","",0,null,null).getJSONArray("rows").length()==1)
                check(ledger.status().getString("next")=="002")
                ledger.resumeBill(spare.getString("id"))
                check(ledger.status().getJSONObject("draft").toString()==spare.toString())
            }
            open().use { ledger ->
                check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="002")
                check(ledger.status().getJSONObject("draft").getJSONObject("party").getString("name")=="Retained draft")
                // Same-boot wall time jumps remain locked, and cannot be confirmed.
                val prior=clock
                clock=Reading(clock.utc+60_000,clock.uptime+1_000,clock.boot)
                check(!ledger.status().getBoolean("ready"))
                check(runCatching { ledger.confirmStandaloneClock(clock.day().toString()) }.isFailure)
                clock=Reading(prior.utc-1_000,1_000,2)
                check(runCatching { ledger.confirmStandaloneClock(clock.day().toString()) }.isFailure)
                // Reboot on the next Kolkata business day; require explicit date acknowledgment.
                clock=Reading(prior.utc+180_000,1_000,2)
                check(!ledger.status().getBoolean("ready") && ledger.status().getBoolean("confirmDateRequired"))
                ledger.confirmStandaloneClock(clock.day().toString())
                check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="001")
                val next=bill(ledger,"New year")
                ledger.saveBill(next.toString())
                val issued=ledger.issueBill(next,"phone")
                check(issued.getString("number")=="001" && issued.getInt("year")==2027)
                check(ledger.page("invoices","",0,null,null).getJSONArray("rows").length()==2)
                check(ledger.page("drafts","",0,null,null).getJSONArray("rows").length()==1)
                check(ledger.status().getString("next")=="002")
                check(runCatching { ledger.beginEnrollment(Endpoint("127.0.0.1",3037,"fixture")) }.isFailure)
            }
        } finally {
            fixtureOriginal?.let { id ->
                File(targetContext.filesDir,"phase02-originals/$id.pdf").delete()
                File(targetContext.filesDir,"phase02-originals/$id.sha256").delete()
            }
            targetContext.deleteDatabase(database)
            val store=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            store.aliases().toList().filter { it.startsWith(namespace+"-") }.forEach(store::deleteEntry)
        }
    }

    private fun draftLifecycle() {
        // A unique fixture database and Keystore namespace never touch the enrolled pilot.
        val namespace = "counter-phase05r-fixture-" + UUID.randomUUID()
        val database = namespace + ".db"
        val clock = Reading(Instant.parse("2027-01-01T12:00:00Z").toEpochMilli(), 8000, 1)
        fun open() = PilotLedger(targetContext, { clock }, PilotKeys(namespace), database)
        val ledger = open()
        val originalId: String
        val blankId: String
        val spareId: String
        try {
            if (BuildConfig.EDITION_ID == "public") {
                ledger.saveStandaloneProfile(BillRules.emptyProfile().put("name","Synthetic shop")
                    .put("gstin","37AAAAA0000A1Z0").put("address","Example road").put("state","37").toString())
            }
            ledger.beginEnrollment(Endpoint("127.0.0.1", 3037, "fixture"))
            ledger.finishEnrollment(JSONObject().put("seed",1).put("utc",Instant.ofEpochMilli(clock.utc).toString())
                .put("authority",JSONObject().put("holder","phone").put("revision",1).put("grantId","draft-test-fixture")))
            val spare = ledger.newBill().put("party",JSONObject().put("name","Synthetic retained draft"))
            spareId = spare.getString("id")
            ledger.saveBill(spare.toString())
            val bill = ledger.newBill().put("party",JSONObject().put("name","Synthetic fixture").put("address","Example address"))
                .put("items",JSONArray().put(JSONObject().put("description","Example ball").put("hsn","9506")
                    .put("quantity","1").put("unit","Nos").put("price","118").put("list_price","118").put("rate",18)))
            originalId=bill.getString("id")
            val bad=JSONObject(bill.toString()).put("items",JSONArray())
            ledger.saveBill(bad.toString())
            check(runCatching { ledger.issueBill(bad,"phone") }.isFailure)
            check(ledger.status().getJSONObject("draft").toString()==bad.toString())
            check(ledger.status().getString("next")=="001")
            ledger.saveBill(bill.toString())
            val receipt=ledger.issueBill(bill,"phone")
            check(receipt.getString("number")=="001")
            val next=ledger.status().getJSONObject("draft")
            blankId=next.getString("id")
            check(blankId!=originalId && next.getJSONArray("items").length()==0 && next.getJSONObject("party").length()==0)
            check(ledger.status().getString("next")=="002")
            check(ledger.writableDatabase.rawQuery("SELECT value FROM mobile_billing WHERE key=?",arrayOf("draft:"+spare.getString("id"))).use { row ->
                row.moveToFirst() && row.getString(0)==spare.toString()
            })
            check(ledger.issueBill(bill,"phone").toString()==receipt.toString())
            val originals=Originals(targetContext)
            val original=originals.local(receipt,ledger)
            val digest=hash(original.readBytes())
            check(hash(originals.local(receipt,ledger).readBytes())==digest)
            check(originals.thumbnail(original).getInt("pages")>=1)
            check(ledger.status().getString("next")=="002")
        } finally { ledger.close() }
        try {
            open().use { reopened ->
                check(reopened.status().getJSONObject("draft").getString("id")==blankId)
                check(reopened.status().getString("next")=="002")
                check(reopened.status().getInt("savedDraftCount")==1)
                reopened.deleteDraft(spareId)
                check(reopened.status().getInt("savedDraftCount")==0)
                check(reopened.status().getString("next")=="002")
                check(runCatching { reopened.deleteDraft(originalId) }.isFailure)
            }
            open().use { afterDelete ->
                check(afterDelete.status().getInt("savedDraftCount")==0)
                check(afterDelete.page("invoices","",0,null,null).getJSONArray("rows").length()==1)
            }
        } finally {
            targetContext.deleteDatabase(database)
            val store=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            store.aliases().toList().filter { it.startsWith(namespace+"-") }.forEach(store::deleteEntry)
            val folder=File(targetContext.filesDir,"phase02-originals")
            File(folder,"$originalId.pdf").delete()
            File(folder,"$originalId.sha256").delete()
        }
    }
}
