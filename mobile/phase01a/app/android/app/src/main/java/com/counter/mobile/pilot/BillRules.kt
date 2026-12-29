package com.counter.mobile.pilot

import java.math.BigDecimal
import java.math.RoundingMode
import java.time.LocalDate
import java.util.Locale
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

internal object BillRules {
    const val ENGINE = "inclusive-group-v1"
    const val TEMPLATE = "v1.2-measured"
    const val PRODUCTION_TEMPLATE = "v1.2-recipient-v1"
    private val states = setOf("01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12",
        "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "24", "26", "27", "29",
        "30", "31", "32", "33", "34", "35", "36", "37", "38")
    private val gstin = Regex("[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
    private val uin = Regex("[0-9]{2}[A-Z]{3}[0-9]{5}[A-Z0-9]{5}")

    fun emptyProfile(production: Boolean = false) = JSONObject().put("name", "").put("gstin", "")
        .put("state", "").put("series", if (production) "INV" else "TST").put("address", "").put("phone", "")
        .put("bank", "").put("terms", "")

    fun profile() = if (BuildConfig.EDITION_ID == "private") {
        JSONObject().put("name", "Example Fixture Supplier").put("gstin", "37AAAAA0000A1Z0")
            .put("state", "37").put("series", "TST").put("address", "1 Example Street").put("phone", "")
            .put("bank", "").put("terms", "")
    } else emptyProfile()

    private fun clean(row: JSONObject, field: String, max: Int): String {
        val value = if (row.has(field) && !row.isNull(field)) row.get(field) else ""
        require(value is String) { "Enter text for $field." }
        val checked = value.replace("\r\n", "\n").replace('\r', '\n').trim()
        require(checked.codePointCount(0, checked.length) <= max && checked.none { it < ' ' && it != '\n' }) {
            "Check the $field field (up to $max characters)."
        }
        return checked
    }

    private fun decimal(value: String, places: Int, maximum: Long, label: String, positive: Boolean = false): BigDecimal {
        require(Regex("[0-9]{1,10}(\\.[0-9]{1,$places})?").matches(value)) {
            "Enter a valid $label with up to $places decimal places."
        }
        val amount = BigDecimal(value)
        require(amount <= BigDecimal.valueOf(maximum) && (!positive || amount.signum() > 0)) {
            "The $label is outside the supported range."
        }
        return amount
    }

    private fun item(row: JSONObject): JSONObject {
        val description = clean(row, "description", 240)
        val unit = clean(row, "unit", 12)
        val hsn = clean(row, "hsn", 8)
        val quantity = clean(row, "quantity", 15)
        val price = clean(row, "price", 15)
        val list = clean(row, "list_price", 15)
        val rate = row.opt("rate")
        require(description.isNotEmpty() && unit.isNotEmpty()) { "Enter the product description and unit." }
        require(Regex("[0-9]{4,8}").matches(hsn)) { "Enter a 4–8 digit HSN/SAC code." }
        require(rate == 5 || rate == 18) { "Select 5% or 18% GST." }
        decimal(quantity, 3, 999999, "quantity", true)
        decimal(price, 4, 99999999, "selling price")
        if (list.isNotEmpty()) decimal(list, 4, 99999999, "list price")
        return JSONObject().put("description", description).put("unit", unit).put("hsn", hsn)
            .put("quantity", quantity).put("price", price).put("list_price", list).put("rate", rate)
    }

    fun catalogProduct(input: JSONObject): JSONObject = item(input)

    fun catalogCustomer(input: JSONObject): JSONObject {
        val checked = validatedParty(input)
        require(checked.getString("name").isNotEmpty()) { "Enter the customer name." }
        return checked
    }

    private fun validatedParty(party: JSONObject): JSONObject {
        val name = clean(party, "name", 100)
        val address = clean(party, "address", 240)
        val mobile = clean(party, "mobile", 22)
        val identifier = clean(party, "gstin", 15).uppercase(Locale.ROOT)
        require(identifier.isEmpty() || (identifier.take(2) in states && (gstin.matches(identifier) || uin.matches(identifier)))) {
            "Enter a valid customer GSTIN / UIN."
        }
        if (mobile.isNotEmpty()) {
            val digits = mobile.filter { it in '0'..'9' }
            val key = when {
                mobile.startsWith("+") && Regex("91[6-9][0-9]{9}").matches(digits) -> digits.drop(2)
                mobile.startsWith("+") -> "+$digits"
                Regex("0[6-9][0-9]{9}").matches(digits) -> digits.drop(1)
                else -> digits
            }
            require(Regex("\\+?[0-9 ()-]{7,22}").matches(mobile) &&
                Regex("(\\+[1-9][0-9]{6,14}|[0-9]{7,15})").matches(key)) { "Enter a valid customer mobile number." }
        }
        return JSONObject().put("name", name).put("address", address)
            .put("gstin", identifier).put("mobile", mobile)
    }

    fun validatedProfile(input: JSONObject, production: Boolean = false): JSONObject {
        val fields = mapOf("name" to 100, "address" to 240, "phone" to 25, "gstin" to 15,
            "state" to 2, "series" to 5, "bank" to 200, "terms" to 440)
        require(input.keys().asSequence().toSet() == fields.keys) { "Invalid business profile fields." }
        val result = JSONObject()
        for ((field, maximum) in fields) {
            val value = clean(input, field, maximum)
            require(input.getString(field) == value) { "The business profile is not normalized." }
            result.put(field, value)
        }
        val state = result.getString("state")
        val registration = result.getString("gstin")
        require(state in states && gstin.matches(registration) && registration.startsWith(state) &&
            result.getString("name").isNotEmpty() && result.getString("address").isNotEmpty() &&
            result.getString("series") == (if (production) "INV" else "TST")) { "The business profile is invalid for this billing environment." }
        return result
    }

    data class Invoice(val draft: JSONObject, val result: JSONObject, val words: String,
                       val profile: JSONObject, val profileRevision: Long)

    fun invoice(input: JSONObject, profile: JSONObject = profile(), profileRevision: Long = 1): Invoice {
        val id = input.getString("id")
        require(UUID.fromString(id).toString() == id) { "Invalid draft ID." }
        val date = clean(input, "date", 10)
        require(Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}").matches(date) &&
            LocalDate.parse(date).year in 2000..2099) { "Enter a valid invoice date." }
        val supply = clean(input, "supply", 2)
        require(supply in states) { "Select a place of supply." }
        require(!input.optBoolean("reverse") && !input.has("correction_of")) {
            "This billing workflow supports ordinary domestic goods."
        }
        val transaction = input.optString("transaction")
        require(transaction.isEmpty() || transaction == "ordinary-domestic-goods") {
            "This billing workflow supports ordinary domestic goods."
        }
        val interstate = supply != profile.getString("state")
        require(interstate || profile.getString("state") !in setOf("04","26","31","35","38")) {
            "Local UTGST is outside the current invoice template."
        }
        val taxType = if (interstate) "interstate" else "intrastate"
        require(!input.has("tax_type") || input.getString("tax_type") == taxType) { "Check the place of supply and GST type." }
        val party = validatedParty(input.getJSONObject("party"))
        val items = input.getJSONArray("items")
        require(items.length() in 1..250) { "Add between 1 and 250 products." }
        val normalized = JSONArray()
        val lines = JSONArray()
        val grouped = sortedMapOf<Int, Long>()
        for (index in 0 until items.length()) {
            val row = item(items.getJSONObject(index))
            normalized.put(row)
            val gross = BigDecimal(row.getString("quantity")).multiply(BigDecimal(row.getString("price")))
                .movePointRight(2).setScale(0, RoundingMode.HALF_UP).longValueExact()
            lines.put(gross.toString())
            val rate = row.getInt("rate")
            grouped[rate] = Math.addExact(grouped[rate] ?: 0, gross)
        }
        val groups = JSONArray()
        var grand = 0L
        var bases = 0L
        var central = 0L
        for ((rate, gross) in grouped) {
            val taxable = BigDecimal.valueOf(gross).movePointRight(2)
                .divide(BigDecimal.valueOf((100 + rate).toLong()), 0, RoundingMode.HALF_UP).longValueExact()
            groups.put(taxes(gross, taxable, (gross - taxable + 1) / 2, interstate).put("rate", rate))
            grand = Math.addExact(grand, gross)
            bases = Math.addExact(bases, taxable)
            central = Math.addExact(central, (gross - taxable + 1) / 2)
        }
        require(grand > 0) { "The invoice total must be greater than ₹0.00." }
        require((party.getString("gstin").isEmpty() && !interstate && grand < 5_000_000) || (party.getString("name").isNotEmpty() && party.getString("address").isNotEmpty())) {
            "Enter the recipient name and address for this invoice."
        }
        val draft = JSONObject().put("id", id).put("date", date).put("supply", supply).put("reverse", false)
            .put("revision", input.optLong("revision", 0)).put("edit_index", -1).put("entry", JSONObject())
            .put("items", normalized)
            .put("party", party)
        // Keep optional draft fields identical to the saved desktop request.
        if (input.has("tax_type")) draft.put("tax_type", taxType)
        if (input.has("transaction")) draft.put("transaction", transaction)
        return Invoice(draft, JSONObject().put("lines", lines).put("groups", groups)
            .put("totals", taxes(grand, bases, central, interstate)), amountWords(grand), profile, profileRevision)
    }

    private fun taxes(gross: Long, taxable: Long, cgst: Long, interstate: Boolean): JSONObject =
        JSONObject().put("gross", gross.toString()).put("taxable", taxable.toString())
            .put("tax", (gross - taxable).toString())
            .put("cgst", if (interstate) JSONObject.NULL else cgst.toString())
            .put("sgst", if (interstate) JSONObject.NULL else (gross - taxable - cgst).toString())
            .put("igst", if (interstate) (gross - taxable).toString() else JSONObject.NULL)

    private val words = "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen".split(' ')
    private val tens = "x x Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split(' ')
    private fun wordsFor(n: Long): String {
        if (n < 20) return words[n.toInt()]
        for ((scale, label) in listOf(10000000L to "Crore", 100000L to "Lakh", 1000L to "Thousand", 100L to "Hundred")) {
            if (n >= scale) return wordsFor(n / scale) + " " + label + (if (n % scale == 0L) "" else " " + wordsFor(n % scale))
        }
        return tens[(n / 10).toInt()] + (if (n % 10 == 0L) "" else " " + words[(n % 10).toInt()])
    }
    private fun amountWords(n: Long): String {
        val whole = n / 100
        val fraction = n % 100
        return wordsFor(whole) + (if (whole == 1L) " Rupee" else " Rupees") +
            (if (fraction == 0L) "" else " and " + wordsFor(fraction) + if (fraction == 1L) " Paisa" else " Paise") + " Only"
    }
}
