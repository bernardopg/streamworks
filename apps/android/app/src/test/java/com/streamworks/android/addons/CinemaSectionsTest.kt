package com.streamworks.android.addons

import com.streamworks.android.data.AddonSection
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** ADD-23: a regra das seções responde igual à de `src/cinema_sections.py`. */
class CinemaSectionsTest {
    private val vectors: JsonObject by lazy {
        val file = generateSequence(File("").absoluteFile) { it.parentFile }
            .map { File(it, "tests/fixtures/addons/section_vectors.json") }.first { it.isFile }
        Json.parseToJsonElement(file.readText()).jsonObject
    }

    private fun rows(key: String) = vectors.getValue(key).jsonArray.map { it.jsonObject }
    private fun JsonObject.text(key: String) = getValue(key).jsonPrimitive.content
    private fun JsonObject.names() = getValue("names").jsonArray.map { it.jsonPrimitive.content }.toTypedArray()

    @Test
    fun shelfNamesFollowTheSharedVectors() {
        assertTrue(rows("classify").size >= 30)
        for (row in rows("classify")) assertEquals(row.toString(), row.text("section"), CinemaSections.classify(*row.names()))
    }

    @Test
    fun catalogTypeWinsAndLiveStaysApart() {
        for (row in rows("catalogs")) {
            assertEquals(row.toString(), row.text("section"), CinemaSections.forCatalog(row.text("type"), *row.names()))
        }
    }

    @Test
    fun presentSectionsKeepTheOrderAndTheCount() {
        assertEquals(AddonContract.SECTION_TYPES, CinemaSections.LABELS.keys.toList())
        assertEquals(
            listOf(AddonSection("anime", "Animes", 2), AddonSection("desenho", "Desenhos", 1)),
            CinemaSections.present(listOf("desenho", "movie", "anime", "live", "anime", "")),
        )
        assertEquals("", CinemaSections.classify())
    }
}
