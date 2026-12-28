package com.counter.mobile.pilot

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.pdf.PdfDocument
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import kotlin.math.ceil
import kotlin.math.roundToInt

/** Draws the private, versioned page specification using Android's local PDF canvas. */
internal class InvoicePdf(private val context: Context) {
    private val spec by lazy {
        context.assets.open("invoice-v1.2.json").bufferedReader().use { JSONObject(it.readText()) }
            .also { check(it.getString("version") == BillRules.TEMPLATE) }
    }
    private val normal by lazy {
        Typeface.createFromAsset(context.assets, BuildConfig.INVOICE_FONT_REGULAR)
    }
    private val bold by lazy {
        Typeface.createFromAsset(context.assets, BuildConfig.INVOICE_FONT_BOLD)
    }
    private val ink = Color.rgb(32, 32, 32)
    private val grid = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = ink; strokeWidth = 0.6f }
    private val fill = Paint().apply { color = Color.rgb(239, 240, 241) }
    private val states by lazy { spec.getJSONObject("states") }

    fun render(receipt: JSONObject, production: Boolean = false): ByteArray {
        require(receipt.getBoolean("synthetic") == !production &&
            receipt.getString("templateVersion") == (if (production) BillRules.PRODUCTION_TEMPLATE else BillRules.TEMPLATE)) {
            "The document does not belong to this billing environment."
        }
        val draft = receipt.getJSONObject("draft")
        val data = receipt.getJSONObject("profile")
        val part = draft.getJSONObject("party")
        val result = receipt.getJSONObject("result")
        val total = result.getJSONObject("totals")
        val groups = result.getJSONArray("groups").objects().associateBy { it.getInt("rate") }
        val items = draft.getJSONArray("items").objects()
        val bank = data.getString("bank")
        val fields = mapOf(
            "gstin" to data.getString("gstin"), "business" to data.getString("name"),
            "address" to data.getString("address"), "phone" to data.getString("phone"),
            "buyer" to part.getString("name"), "buyerAddress" to part.getString("address"),
            "buyerMobile" to part.getString("mobile"), "buyerGstin" to part.getString("gstin"),
            "number" to receipt.getString("number"),
            "date" to LocalDate.parse(receipt.getString("date")).format(DateTimeFormatter.ofPattern("dd/MM/uuuu", java.util.Locale.ROOT)),
            "supply" to draft.getString("supply").let { "$it - " + states.getString(it) },
            "reverse" to if (draft.getBoolean("reverse")) "Yes" else "No",
            "gross" to money(total, "gross"), "words" to receipt.getString("words"),
            "bank" to bank.substringBefore('\n'), "account" to bank.substringAfter('\n', ""),
            "terms" to data.getString("terms")
        )
        val columns = spec.getJSONArray("productX").positions()
        val taxColumns = spec.getJSONArray("taxX").positions()
        val taxY = spec.getJSONArray("taxY").positions()
        val firstRow = spec.point("rowY")
        val body = spec.point("bodyEnd")
        val pageRows = mutableListOf(mutableListOf<Pair<Int, Float>>())
        var y = firstRow
        for ((index, row) in items.withIndex()) {
            val height = maxOf(21f, ceil(wrapped(row.getString("description"), columns[2] - columns[1] - 9.6f, 9f, "").height / SCALE) + 10)
            check(height <= body - firstRow) { "A product exceeds the supported page height." }
            if (y + height > body) {
                pageRows.add(mutableListOf())
                y = firstRow
            }
            pageRows.last().add(index to height)
            y += height
        }
        val pageWidth = spec.point("width").roundToInt()
        val pageHeight = spec.point("height").roundToInt()
        val pdf = PdfDocument()
        try {
            for ((index, rows) in pageRows.withIndex()) {
                val page = pdf.startPage(PdfDocument.PageInfo.Builder(pageWidth, pageHeight, index + 1).create())
                try {
                    val canvas = page.canvas
                    canvas.drawColor(Color.WHITE)
                    draw(canvas, "header", fields, production)
                    cells(canvas, columns, spec.point("headerY"), firstRow,
                        spec.getJSONArray("productLabels").strings(), left = setOf(1), wrap = setOf(2), title = true)
                    y = firstRow
                    for ((row, height) in rows) {
                        val item = items[row]
                        cells(canvas, columns, y, y + height, listOf(
                            (row + 1).toString(), item.getString("description"), item.getString("hsn"),
                            item.getInt("rate").toString() + "%", item.getString("quantity"),
                            item.getString("unit"), price(item.getString("list_price")), price(item.getString("price")),
                            money(result.getJSONArray("lines").getString(row))
                        ), left = setOf(1), right = setOf(4, 6, 7, 8), wrap = setOf(1))
                        y += height
                        line(canvas, columns.first(), y, columns.last(), y)
                    }
                    if (index == pageRows.lastIndex) {
                        draw(canvas, "footer", fields)
                        cells(canvas, taxColumns, taxY[0], taxY[1], spec.getJSONArray("taxLabels").strings(), title = true)
                        listOf(5, 18, null).forEachIndexed { i, rate ->
                            val values = if (rate == null) total else groups[rate]
                            val label = if (rate == null) "Total" else if (values != null) "$rate%" else ""
                            cells(canvas, taxColumns, taxY[i + 1], taxY[i + 2],
                                listOf(label) + listOf("taxable", "cgst", "sgst", "igst", "tax").map {
                                    if (values == null) "" else money(values, it)
                                }, right = setOf(1, 2, 3, 4, 5), boldCells = i == 2)
                        }
                        val terms = fields.getValue("terms")
                        val lines = terms.lines().filterNot { terms.isEmpty() }
                        val box = spec.getJSONArray("terms")
                        if (lines.size in 1..5 && lines.all { it.codePointCount(0, it.length) <= 75 }) {
                            lines.forEachIndexed { i, value ->
                                text(canvas, value, box.point(0), box.point(1) + 13.2f * i, box.point(2), 12f, 8f, "")
                            }
                        } else {
                            text(canvas, terms, box.point(0), box.point(1) + 0.5f, box.point(2), box.point(3), 8f, "wt")
                        }
                    } else {
                        draw(canvas, "continued", fields)
                    }
                    draw(canvas, "border", fields)
                    if (pageRows.size > 1) draw(canvas, "page", mapOf("page" to "Page ${index + 1} of ${pageRows.size}"))
                    if (!production) draw(canvas, "test", fields)
                } finally {
                    pdf.finishPage(page)
                }
            }
            return ByteArrayOutputStream().use { output -> pdf.writeTo(output); output.toByteArray() }
        } finally {
            pdf.close()
        }
    }

    private fun draw(canvas: Canvas, section: String, values: Map<String, String>, production: Boolean = false) {
        val commands = spec.getJSONArray(section)
        for (i in 0 until commands.length()) {
            val row = commands.getJSONArray(i)
            val x = row.point(1)
            val y = row.point(2)
            val a = row.point(3)
            val b = row.point(4)
            when (row.getString(0)) {
                "line" -> line(canvas, x, y, a, b)
                "fill" -> canvas.drawRect(x, y, a, b, fill)
                "box" -> {
                    line(canvas, x, y, a, y)
                    line(canvas, x, b, a, b)
                    line(canvas, x, y, x, b)
                    line(canvas, a, y, a, b)
                }
                "text" -> {
                    val label = row.getString(5)
                    val content = if (production && section == "header" && label == "Original Copy")
                        "ORIGINAL FOR RECIPIENT" else TOKEN.replace(label) { values.getValue(it.groupValues[1]) }
                    text(canvas, content, x, y, a, b, row.point(6), row.getString(7))
                }
                else -> error("Unsupported private invoice drawing instruction.")
            }
        }
    }

    private fun line(canvas: Canvas, x1: Float, y1: Float, x2: Float, y2: Float) =
        canvas.drawLine(x1, y1, x2, y2, grid)

    private fun cells(canvas: Canvas, edges: List<Float>, y: Float, end: Float, values: List<String>,
                      left: Set<Int> = emptySet(), right: Set<Int> = emptySet(), wrap: Set<Int> = emptySet(),
                      title: Boolean = false, boldCells: Boolean = false) {
        values.forEachIndexed { i, value ->
            val alignment = if (i in left) "" else if (i in right) "r" else "c"
            val flags = alignment + (if (title || boldCells) "b" else "") + (if (i in wrap) "w" else "")
            text(canvas, value, edges[i] + 4.8f, y + 1, edges[i + 1] - edges[i] - 9.6f, end - y - 2,
                if (title) 8.5f else 9f, flags)
        }
    }

    private fun paint(size: Float, flags: String) = TextPaint(Paint.ANTI_ALIAS_FLAG or Paint.SUBPIXEL_TEXT_FLAG).apply {
        color = ink
        typeface = if ('b' in flags) bold else normal
        textSize = (size * SCALE).roundToInt().toFloat()
    }

    private fun wrapped(value: String, width: Float, size: Float, flags: String): StaticLayout {
        val alignment = if ('c' in flags) Layout.Alignment.ALIGN_CENTER
        else if ('r' in flags) Layout.Alignment.ALIGN_OPPOSITE else Layout.Alignment.ALIGN_NORMAL
        return StaticLayout.Builder.obtain(value, 0, value.length, paint(size, flags), maxOf(1, (width * SCALE).toInt()))
            .setAlignment(alignment).setIncludePad(false)
            .setBreakStrategy(Layout.BREAK_STRATEGY_SIMPLE).setHyphenationFrequency(Layout.HYPHENATION_FREQUENCY_NONE)
            .build()
    }

    private fun text(canvas: Canvas, value: String, x: Float, y: Float, width: Float, height: Float, size: Float, flags: String) {
        if (value.isEmpty()) return
        var font = size
        canvas.save()
        canvas.translate(x, y)
        canvas.scale(1 / SCALE, 1 / SCALE)
        if ('w' in flags) {
            var layout = wrapped(value, width, font, flags)
            while (font > 6.5f && layout.height > height * SCALE) {
                font -= 0.5f
                layout = wrapped(value, width, font, flags)
            }
            if ('t' !in flags) canvas.translate(0f, maxOf(0f, (height * SCALE - layout.height) / 2))
            layout.draw(canvas)
        } else {
            var paint = paint(font, flags)
            while (font > 6.5f && paint.measureText(value) > width * SCALE) {
                font -= 0.5f
                paint = paint(font, flags)
            }
            val measured = paint.measureText(value)
            val left = if ('r' in flags) width * SCALE - measured else if ('c' in flags) (width * SCALE - measured) / 2 else 0f
            val metrics = paint.fontMetrics
            canvas.drawText(value, left, (height * SCALE - metrics.ascent - metrics.descent) / 2, paint)
        }
        canvas.restore()
    }

    private fun money(data: JSONObject, key: String) = if (data.isNull(key)) "" else money(data.getString(key))
    private fun money(raw: String): String {
        val digits = raw.padStart(3, '0')
        val rupees = digits.dropLast(2)
        val prefix = rupees.dropLast(3).reversed().chunked(2).joinToString(",").reversed()
        return (if (prefix.isEmpty()) rupees else "$prefix," + rupees.takeLast(3)) + "." + digits.takeLast(2)
    }

    private fun price(value: String) = when {
        value.isEmpty() -> ""
        '.' !in value -> "$value.00"
        value.substringAfter('.').length == 1 -> value + "0"
        else -> value
    }

    private fun JSONObject.point(key: String) = getDouble(key).toFloat()
    private fun JSONArray.point(i: Int) = getDouble(i).toFloat()
    private fun JSONArray.positions() = (0 until length()).map { point(it) }
    private fun JSONArray.strings() = (0 until length()).map(::getString)
    private fun JSONArray.objects() = (0 until length()).map(::getJSONObject)

    companion object {
        private const val SCALE = 4f
        private val TOKEN = Regex("""\{([A-Za-z]+)\}""")
    }
}
