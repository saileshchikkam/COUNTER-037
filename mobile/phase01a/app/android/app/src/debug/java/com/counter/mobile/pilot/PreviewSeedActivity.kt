package com.counter.mobile.pilot

import android.app.Activity
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject

/**
 * Debug-source-set only. Generates reproducible synthetic receipts with the real engine
 * in each distinct preview application's store. Never opens a production app store.
 */
class PreviewSeedActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!BuildConfig.DEBUG || !packageName.endsWith(".preview") ||
            !(Build.HARDWARE.contains("ranchu") || Build.HARDWARE.contains("goldfish"))) {
            finish()
            return
        }
        Thread {
            try {
                PilotLedger(this).use { ledger ->
                    val state = ledger.status()
                    val existing = ledger.enrollment()
                    val pin = "phase05h-preview-fixture"
                    check(existing == null || existing.endpoint.pin.isEmpty() ||
                        (existing.endpoint.pin == pin && existing.endpoint.host == "127.0.0.1" && existing.endpoint.port == 1)) {
                        "Preview fixtures require an isolated synthetic enrollment."
                    }
                    val product = { name: String, hsn: String, price: String, rate: Int ->
                        JSONObject().put("description",name).put("hsn",hsn).put("quantity","1")
                            .put("unit","Nos").put("price",price).put("list_price",price).put("rate",rate)
                    }
                    val products = listOf(
                        product("Training cricket bat","9506","1250",18),
                        product("Practice tennis ball","9506","180",5),
                        product("Indoor shuttle set","9506","460",18),
                        product("Sports grip tape","9506","120",5)
                    )
                    val customers = listOf("Example Walk-in", "Sample Sports Club", "Demo Academy")
                    if (BuildConfig.EDITION_ID == "public" && state.optBoolean("setupRequired")) {
                        ledger.activateStandalone()
                        ledger.saveStandaloneProfile(JSONObject().put("name","Example Sports Counter")
                            .put("gstin","37AAAAA0000A1Z0").put("state","37").put("series","TST")
                            .put("address","1 Example Street").put("phone","").put("bank","").put("terms","").toString())
                    }
                    // Same synthetic enrollment path as the existing InvoicePdfProbe; this
                    // is a test-only witness with no real desktop listener or certificate.
                    if (ledger.enrollment()?.ready != true) {
                        ledger.beginEnrollment(Endpoint("127.0.0.1",1,pin))
                        ledger.finishEnrollment(JSONObject().put("seed",1).put("utc",java.time.Instant.now().toString())
                            .put("authority",JSONObject().put("holder","phone").put("revision",1).put("grantId","preview-fixture")))
                    }
                    val prefs = getSharedPreferences("counter-preview-fixtures", MODE_PRIVATE)
                    // A synthetic debug witness is intentionally offline. Restore its clock anchor
                    // after emulator restart only; the release ledger has no such test path.
                    val fixture = ledger.enrollment()
                    if (prefs.getBoolean("seeded", false) && fixture?.ready == true &&
                        fixture.endpoint.pin == pin && fixture.endpoint.host == "127.0.0.1" && fixture.endpoint.port == 1) {
                        val boot = android.provider.Settings.Global.getInt(contentResolver,
                            android.provider.Settings.Global.BOOT_COUNT, -1)
                        check(boot >= 0)
                        ledger.writableDatabase.execSQL("UPDATE authority SET utc=?,uptime=?,boot=? WHERE id=1",
                            arrayOf<Any>(System.currentTimeMillis(),android.os.SystemClock.elapsedRealtime(),boot))
                    }
                    if (!prefs.getBoolean("seeded", false)) {
                        check(ledger.status().optInt("todayCount") == 0 &&
                            ledger.status().optJSONArray("recent")?.length() == 0) { "Preview store already has invoices." }
                        if (ledger.status().optInt("catalogPending")==0) {
                            for (p in products) ledger.queueCatalog("products",p.toString(),null,null)
                            for (name in customers) ledger.queueCatalog("customers",JSONObject()
                                .put("name",name).put("address","Example Town").put("mobile","").put("gstin","").toString(),null,null)
                        }
                        repeat(4) { i ->
                            val draft = ledger.newBill().put("party", JSONObject().put("name",customers[i%customers.size]))
                                .put("items", JSONArray().put(JSONObject(products[i].toString()).put("quantity",(i+1).toString()))
                                    .also { if (i==2) it.put(products[1]) })
                            ledger.saveBill(draft.toString())
                            val receipt = ledger.issueBill(draft, "phone")
                            Originals(this).local(receipt, ledger)
                        }
                        ledger.freshBill()
                        prefs.edit().putBoolean("seeded",true).apply()
                    }
                    if (intent.getStringExtra("scenario") == "draft") {
                        val draft = ledger.status().getJSONObject("draft")
                        check(draft.getJSONArray("items").length()==0 &&
                            draft.getJSONObject("party").length()==0) { "Existing preview draft retained." }
                        draft.put("party",JSONObject().put("name","Sample Sports Club").put("address","Example Town"))
                            .put("items",JSONArray().put(products[0]).put(JSONObject(products[1].toString()).put("quantity","3")))
                        ledger.saveBill(draft.toString())
                    }
                    Log.i("CounterPreview","Synthetic preview fixtures ready")
                }
            } catch (error:Exception) {
                Log.e("CounterPreview","Fixture preparation stopped: "+error.message)
            } finally {
                runOnUiThread {
                    startActivity(Intent(this,MainActivity::class.java))
                    finish()
                }
            }
        }.start()
    }
}
