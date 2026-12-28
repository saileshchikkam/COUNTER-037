package com.counter.mobile.pilot

import org.json.JSONObject

/** Reviewed production scope; no live business approval is supplied by the candidate. */
internal class ProductionScope private constructor(
    val registration: String, val state: String, val revision: String, val approvalId: String,
    val firstYear: Int, val firstOrdinal: Long, val firstNumber: String,
    private val goods: Map<String, Int>,
) {
    fun approves(profile: JSONObject): Boolean =
        profile.optString("gstin") == registration && profile.optString("state") == state &&
            profile.optString("series") == "INV"

    fun checkBill(bill: BillRules.Invoice) {
        check(approves(bill.profile)) { "The supplier is outside the reviewed production scope." }
        require(bill.draft.optString("transaction") == "ordinary-domestic-goods") {
            "Confirm ordinary domestic goods before production issuance."
        }
        val items = bill.draft.getJSONArray("items")
        for (i in 0 until items.length()) {
            val item = items.getJSONObject(i)
            require(goods[item.getString("hsn")] == item.getInt("rate")) {
                "A product HSN or GST rate is outside the accountant-approved scope."
            }
        }
    }

    companion object {
        // A separately reviewed, edition-specific configuration must be supplied
        // before a production build is authorized. Never include private approval
        // information in a distributed public artifact.
        private val APPROVED_POLICY: JSONObject? = null
        fun configured(): ProductionScope? = APPROVED_POLICY?.let(::reviewed)

        fun reviewed(raw: JSONObject): ProductionScope {
            require(raw.getString("edition") == BuildConfig.EDITION_ID)
            require(raw.getString("operatingModel") == "standalone")
            val registration = raw.getString("gstin")
            val state = raw.getString("state")
            val revision = raw.getString("revision")
            val firstYear = raw.getInt("firstYear")
            val firstOrdinal = raw.getLong("firstOrdinal")
            val firstNumber = raw.getString("firstNumber")
            require(Regex("[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]").matches(registration) &&
                registration.startsWith(state) && state.length == 2 && revision.isNotBlank() &&
                firstYear in 2000..2099 && firstOrdinal in 1L..9999999999999999L &&
                Regex("[A-Z0-9/-]{1,16}").matches(firstNumber)) { "The reviewed production scope is invalid." }
            val accepted = raw.getJSONObject("goods")
            val goods = accepted.keys().asSequence().associateWith { hsn ->
                val rate = accepted.get(hsn)
                require(Regex("[0-9]{4,8}").matches(hsn) && rate is Int && rate in setOf(5, 18)) {
                    "Production approval contains an unsupported product classification."
                }
                rate
            }
            require(goods.isNotEmpty())
            return ProductionScope(registration, state, revision, hash(canonicalJson(raw).toByteArray(Charsets.UTF_8)),
                firstYear, firstOrdinal, firstNumber, goods)
        }
    }
}
