package com.streamworks.android.addons

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/**
 * ADD-01: os mesmos vetores de `tests/fixtures/addons/` que o Python lê
 * (`tests/test_addons.py`). Um vetor novo vale para os dois validadores.
 */
class AddonContractVectorsTest {
    private val json = Json

    private fun vectors(name: String, key: String): List<JsonObject> {
        var dir: File? = File("").absoluteFile
        while (dir != null) {
            val candidate = File(dir, "tests/fixtures/addons/$name")
            if (candidate.isFile) {
                return json.parseToJsonElement(candidate.readText()).jsonObject.getValue(key).jsonArray.map { it.jsonObject }
            }
            dir = dir.parentFile
        }
        throw IllegalStateException("tests/fixtures/addons/$name não encontrado")
    }

    @Test
    fun manifestVectorsMatchThePythonValidator() {
        val all = vectors("manifest_vectors.json", "manifests")
        assertTrue(all.size >= 12)
        for (vector in all) {
            val label = vector.getValue("name").jsonPrimitive.content
            val raw = vector.getValue("manifest").toString()
            if (!vector.getValue("valid").jsonPrimitive.boolean) {
                val expected = Regex(vector.getValue("error").jsonPrimitive.content)
                try {
                    AddonContract.parseManifest(raw)
                    fail("$label: deveria recusar")
                } catch (error: AddonContractException) {
                    assertTrue("$label: ${error.message}", expected.containsMatchIn(error.message.orEmpty()))
                }
                continue
            }
            val parsed = AddonContract.parseManifest(raw)
            val expect = vector.getValue("expect").jsonObject
            assertEquals(label, expect.getValue("id").jsonPrimitive.content, parsed.id)
            assertEquals(label, expect.getValue("catalogs").jsonPrimitive.int, parsed.catalogs.size)
            assertEquals(label, expect.getValue("resources").jsonArray.map { it.jsonPrimitive.content }, parsed.resources.map { it.name })
            assertEquals(label, expect.getValue("adult").jsonPrimitive.boolean, parsed.adult)
            assertEquals(label, expect.getValue("p2p").jsonPrimitive.boolean, parsed.p2p)
            assertEquals(label, expect.getValue("configurable").jsonPrimitive.boolean, parsed.configurable)
            expect["logo"]?.let { assertEquals(label, it.jsonPrimitive.content, parsed.logo) }
            expect["name"]?.let { assertEquals(label, it.jsonPrimitive.content, parsed.name) }
            expect["description"]?.let { assertEquals(label, it.jsonPrimitive.content, parsed.description) }
        }
    }

    @Test
    fun streamVectorsMatchThePythonValidator() {
        val all = vectors("stream_vectors.json", "streams")
        assertTrue(all.size >= 14)
        for (vector in all) {
            val label = vector.getValue("name").jsonPrimitive.content
            val kind = vector.getValue("kind").jsonPrimitive.content
            val stream = vector.getValue("stream")
            assertEquals(label, kind, AddonContract.classifyStream(stream))
            val parsed = AddonContract.parseStream(stream)
            if (kind.isEmpty()) {
                assertNull(label, parsed)
                continue
            }
            assertNotNull(label, parsed)
            assertEquals(label, kind, parsed!!.kind)
            val expect = vector["expect"]?.jsonObject ?: continue
            assertEquals(label, expect.getValue("name").jsonPrimitive.content, parsed.name)
            assertEquals(label, expect.getValue("title").jsonPrimitive.content, parsed.title)
            assertEquals(label, expect.getValue("headers").jsonObject.mapValues { it.value.jsonPrimitive.content }, parsed.headers)
            assertEquals(label, expect.getValue("not_web_ready").jsonPrimitive.boolean, parsed.notWebReady)
            assertEquals(label, expect.getValue("size").jsonPrimitive.longOrNull, parsed.size)
            assertEquals(label, expect.getValue("subtitles").jsonPrimitive.int, parsed.subtitles.size)
        }
    }

    @Test
    fun limitsAndGarbageAreRefusedWithAMessage() {
        val big = """{"id":"org.exemplo.x","version":"1.0.0","resources":["stream"],"description":"${"x".repeat(AddonContract.MANIFEST_MAX_BYTES)}"}"""
        assertMessage("maior que o limite") { AddonContract.parseManifest(big) }
        assertMessage("JSON válido") { AddonContract.parseManifest("{") }
        assertMessage("objeto JSON") { AddonContract.parseManifest("[]") }
        val streams = AddonContract.parseStreams(
            """{"streams":[{"url":"https://cdn.exemplo.invalid/a.mkv","name":"a\u0000b   c"},"lixo",{"ytId":"abcDEF123_-"},{"infoHash":"ABCDEF0123456789ABCDEF0123456789ABCDEF01","fileIdx":3},{"externalUrl":"HTTPS://loja.exemplo.invalid/x"}]}""",
        )
        assertEquals(listOf("url", "ytId", "infoHash", "externalUrl"), streams.map { it.kind })
        assertEquals("a b c", streams[0].name)
        assertEquals("abcdef0123456789abcdef0123456789abcdef01", streams[2].infoHash)
        assertEquals(3L, streams[2].fileIdx)
        assertEquals("https://cdn.exemplo.invalid/a.mkv", streams[0].url)
        assertEquals("HTTPS://loja.exemplo.invalid/x", streams[3].url)
        assertEquals(emptyList<AddonStream>(), AddonContract.parseStreams("""{"streams":"não"}"""))
    }

    private fun assertMessage(part: String, block: () -> Unit) {
        try {
            block()
            fail("deveria recusar: $part")
        } catch (error: AddonContractException) {
            assertTrue(error.message, error.message.orEmpty().contains(part))
        }
    }
}
