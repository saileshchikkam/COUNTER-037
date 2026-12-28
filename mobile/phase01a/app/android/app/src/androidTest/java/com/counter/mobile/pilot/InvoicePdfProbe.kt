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
    override fun onCreate(arguments: Bundle?) {
        lifecycle = arguments?.getString("case") == "draft-lifecycle"
        standalone = arguments?.getString("case") == "standalone-qualification"
        super.onCreate(arguments)
        start()
    }

    override fun onStart() {
        val report = Bundle()
        try {
            if (standalone) {
                standaloneQualification()
                report.putString("stream", "\nPASS: standalone profile, local catalogs, archived filtering, multiple saved drafts, first issue, retry, restore, application restart, reboot confirmation, same-boot clock rejection, and FY rollover.\n")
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
        try {
            open().use { ledger ->
                ledger.activateStandalone()
                check(!ledger.status().getBoolean("ready"))
                ledger.saveStandaloneProfile(profile.toString())
                check(ledger.status().getBoolean("ready") && ledger.status().getString("next")=="001")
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
        try {
            if (BuildConfig.EDITION_ID == "public") {
                ledger.saveStandaloneProfile(BillRules.emptyProfile().put("name","Synthetic shop")
                    .put("gstin","37AAAAA0000A1Z0").put("address","Example road").put("state","37").toString())
            }
            ledger.beginEnrollment(Endpoint("127.0.0.1", 3037, "fixture"))
            ledger.finishEnrollment(JSONObject().put("seed",1).put("utc",Instant.ofEpochMilli(clock.utc).toString())
                .put("authority",JSONObject().put("holder","phone").put("revision",1).put("grantId","draft-test-fixture")))
            val spare = ledger.newBill().put("party",JSONObject().put("name","Synthetic retained draft"))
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
