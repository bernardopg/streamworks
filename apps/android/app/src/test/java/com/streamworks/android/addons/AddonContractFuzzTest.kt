package com.streamworks.android.addons

import java.io.File
import java.nio.file.Files
import kotlin.random.Random
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * ADD-14: documentos de addon gerados, como em `tests/test_addon_contract_fuzz.py`.
 * A semente é fixa: um PR não reprova por sorteio, e uma falha se repete.
 * A única exceção que pode sair do contrato é [AddonContractException].
 */
class AddonContractFuzzTest {
    private val random = Random(20261227)

    private val manifest: Map<String, JsonElement> = mapOf(
        "id" to JsonPrimitive("org.exemplo.fuzz"),
        "version" to JsonPrimitive("1.0.0"),
        "name" to JsonPrimitive("Sintético"),
        "types" to JsonArray(listOf(JsonPrimitive("movie"), JsonPrimitive("series"))),
        "resources" to JsonArray(listOf(JsonPrimitive("stream"))),
        "catalogs" to JsonArray(listOf(JsonObject(mapOf("type" to JsonPrimitive("movie"), "id" to JsonPrimitive("a"), "name" to JsonPrimitive("A"))))),
        "idPrefixes" to JsonArray(listOf(JsonPrimitive("tt"))),
        "behaviorHints" to JsonObject(mapOf("adult" to JsonPrimitive(false))),
    )

    private fun text(max: Int = 24): String = buildString {
        repeat(random.nextInt(max)) {
            append(
                when (random.nextInt(5)) {
                    0 -> random.nextInt(0x20).toChar()
                    1 -> "\"\\/:?#%{}[]<>|\t\u00A0".random(random)
                    2 -> random.nextInt(0x80, 0xFFFF).toChar()
                    else -> random.nextInt(0x20, 0x7F).toChar()
                },
            )
        }
    }

    private val keys = listOf("url", "infoHash", "ytId", "externalUrl", "name", "title", "id", "type", "lang", "extra", "request", "clearKeys", "videos", "season")

    private fun value(depth: Int = 3): JsonElement = when (random.nextInt(if (depth == 0) 6 else 9)) {
        0 -> JsonNull
        1 -> JsonPrimitive(random.nextBoolean())
        2 -> JsonPrimitive(random.nextLong())
        3 -> JsonPrimitive(random.nextDouble() * 1e300)
        4 -> JsonPrimitive("https://video.exemplo.invalid/" + text(8))
        5 -> JsonPrimitive(text())
        6 -> JsonArray(List(random.nextInt(5)) { value(depth - 1) })
        else -> JsonObject((0 until random.nextInt(5)).associate { (if (random.nextBoolean()) keys.random(random) else text(8)) to value(depth - 1) })
    }

    private fun document(vararg fields: Pair<String, JsonElement>) = JsonObject(mapOf(*fields)).toString()

    /** O resultado, ou nulo quando o contrato recusou o documento do jeito previsto. */
    private fun <T> accepted(block: () -> T): T? = try { block() } catch (_: AddonContractException) { null }

    @Test
    fun manifestWithAnyFieldReplacedIsRefusedOrUsable() {
        var usable = 0
        repeat(4_000) {
            val key = manifest.keys.random(random)
            val parsed = accepted { AddonContract.parseManifest(JsonObject(manifest + (key to value())).toString()) } ?: return@repeat
            usable++
            assertTrue(parsed.id.isNotEmpty() && parsed.name.isNotEmpty() && parsed.resources.isNotEmpty())
            assertTrue(parsed.catalogs.size <= AddonContract.MAX_CATALOGS)
        }
        assertTrue("o gerador só produziu recusas", usable > 500)
    }

    @Test
    fun hostileNeighboursDoNotHideTheGoodStreamAndSubtitle() {
        repeat(4_000) {
            val track = JsonObject(mapOf("lang" to JsonPrimitive("pt"), "url" to JsonPrimitive("https://video.exemplo.invalid/a"), "id" to value()))
            val tracks = AddonContract.parseSubtitles(document("subtitles" to JsonArray(listOf(value(), track))))
            assertEquals("pt", tracks.last().lang)
            val stream = JsonObject(
                mapOf(
                    "url" to JsonPrimitive("https://video.exemplo.invalid/v"), "title" to JsonPrimitive(text(50)),
                    "behaviorHints" to value(), "subtitles" to JsonArray(listOf(value(), track)),
                ),
            )
            val streams = AddonContract.parseStreams(document("streams" to JsonArray(listOf(value(), stream))))
            assertEquals("https://video.exemplo.invalid/v", streams.last().url)
            assertEquals("pt", streams.last().subtitles.last().lang)
        }
    }

    @Test
    fun catalogAndMetaAcceptAnyShape() {
        repeat(4_000) {
            val item = JsonObject(mapOf("id" to JsonPrimitive("tt1"), "type" to JsonPrimitive("movie"), "name" to JsonPrimitive("Bom"), "genres" to value(), "poster" to value()))
            val page = accepted { AddonContract.parseCatalog(document("metas" to JsonArray(listOf(value(), item)))) }
            assertEquals("Bom", page!!.last().name)
            val meta = JsonObject(mapOf("id" to JsonPrimitive("tt1"), "type" to JsonPrimitive("series"), "name" to JsonPrimitive("Série"), "videos" to value()))
            val sheet = accepted { AddonContract.parseMeta(document("meta" to if (random.nextInt(4) == 0) value() else meta)) }
            if (sheet != null) assertTrue(sheet.videos.size <= AddonContract.MAX_VIDEOS)
        }
    }

    @Test
    fun brokenTextNeverEscapesTheContract() {
        val good = JsonObject(manifest).toString()
        val parsers = listOf<(String) -> Any?>(
            AddonContract::parseManifest, AddonContract::parseCatalog, AddonContract::parseMeta,
            AddonContract::parseStreams, AddonContract::parseSubtitles,
        )
        val inputs = List(2_000) {
            val at = random.nextInt(good.length)
            when (random.nextInt(3)) {
                0 -> good.take(at)
                1 -> good.take(at) + text(6) + good.drop(at)
                else -> good.removeRange(at, (at + random.nextInt(1, 12)).coerceAtMost(good.length))
            }
        } + listOf("", "null", "[]", "\uFEFF$good", "{\"streams\":" + "[".repeat(20_000), "{\"a\":".repeat(20_000))
        for (input in inputs) for (parse in parsers) accepted { parse(input) }
    }

    @Test
    fun brokenListIsRefusedOrStoredWithoutLosingThePrevious() {
        val good = """
            #EXTM3U
            #EXTINF:-1 tvg-logo="https://img.exemplo.invalid/a.png" group-title="Animes",Robôs S01E01
            #EXTVLCOPT:http-user-agent=Player/1
            http://vod.exemplo.invalid/series/u/p/1.mp4|Referer=https://a.exemplo.invalid/
        """.trimIndent()
        val heads = listOf(good, "<?xml version=\"1.0\"?><playlist xmlns=\"http://xspf.org/ns/0/\"><trackList><track><location>http://a.exemplo.invalid/a.ts</location><title>A</title></track></trackList></playlist>", "[playlist]\nFile1=http://a.exemplo.invalid/a.ts\nTitle1=A\n", "[{\"name\":\"A\",\"url\":\"http://a.exemplo.invalid/a.ts\"}]", "canal: A\nfonte: https://a.exemplo.invalid/a.m3u8\nchave: x\n")
        val root = Files.createTempDirectory("fuzz").toFile()
        try {
            val lists = LocalListStore(root) { 1 }
            lists.store(KEY, good.byteInputStream())
            repeat(400) {
                val source = heads.random(random)
                val at = random.nextInt(source.length)
                val broken = source.take(at) + text(12) + source.drop(at + random.nextInt(6))
                accepted { lists.store(KEY, broken.toByteArray().inputStream()) }
                // Recusada ou não, sempre há uma lista inteira para ler.
                val info = lists.info(KEY)!!
                assertTrue(info.live + info.movies + info.series > 0)
                for (kind in listOf("tv", "movie", "episode")) lists.page(KEY, kind)
                info.sectionIds.forEach { section -> assertTrue(lists.sectionPage(KEY, section).isNotEmpty()) }
                assertTrue(!File(root, "$KEY.tmp").exists())
            }
        } finally {
            root.deleteRecursively()
        }
    }

    private companion object { const val KEY = "0123456789" }
}
