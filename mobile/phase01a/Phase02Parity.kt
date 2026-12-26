package com.counter.mobile.pilot

import java.io.File
import org.json.JSONArray

fun main(args: Array<String>) {
    val cases = JSONArray(File(args.single()).readText())
    check(cases.length() == 505)
    for (index in 0 until cases.length()) {
        val fixture = cases.getJSONObject(index)
        val draft = fixture.getJSONObject("draft")
        if (fixture.optBoolean("zero")) {
            check(runCatching { BillRules.invoice(draft) }.exceptionOrNull() is IllegalArgumentException)
        } else {
            val result = BillRules.invoice(draft)
            check(fixture.getJSONObject("result").similar(result.result)) { "Paise mismatch at case $index" }
            check(fixture.getString("words") == result.words) { "Amount in words mismatch at case $index" }
        }
    }
    println("PASS 505 desktop-to-Kotlin billing parity scenarios")
}
