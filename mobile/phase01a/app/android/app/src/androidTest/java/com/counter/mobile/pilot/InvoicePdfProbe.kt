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
    override fun onCreate(arguments: Bundle?) {
        lifecycle = arguments?.getString("case") == "draft-lifecycle"
        super.onCreate(arguments)
        start()
    }

    override fun onStart() {
        val report = Bundle()
        try {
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
            ledger.beginEnrollment(Endpoint("127.0.0.1", 3037, "fixture"))
            ledger.finishEnrollment(JSONObject().put("seed",1).put("utc",Instant.ofEpochMilli(clock.utc).toString()))
            ledger.writableDatabase.execSQL("INSERT INTO mobile_billing VALUES('billing','2')")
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
