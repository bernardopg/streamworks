package com.streamworks.android

import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGrouping
import com.streamworks.android.catalog.Entry
import com.streamworks.android.catalog.SourcesLoader
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import com.streamworks.android.catalog.M3uParser
import com.streamworks.android.catalog.SourceSpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class M3uParserTest {
    @Serializable
    private data class Parsed(
        val title: String, val url: String, val source: String, val group: String,
        val attrs: Map<String, String>, val headers: Map<String, String>, val country: String, val label: String,
        val id: String, val quality: String, val garbage: Boolean,
    )

    @Serializable
    private data class Playlist(
        val sources: String, val specs: List<List<String>>, val content: String,
        val filters: String, val entries: List<Parsed>, val accepted: List<String>,
    )

    private val playlist by lazy { Json.decodeFromString<Playlist>(catalogFixture("playlist").toString()) }
    private val specs by lazy { SourcesLoader.parseSources(playlist.sources) }
    private val parsed by lazy { M3uParser.parseM3u(playlist.content.reader().buffered(), specs.first()) }

    @Test
    fun `fontes seguem parse_source_line`() {
        assertEquals(playlist.specs, specs.map { listOf(it.name, it.url, it.group, it.notes) })
    }

    @Test
    fun `entradas seguem o parser Python`() {
        assertEquals(playlist.entries, parsed.map {
            Parsed(it.title, it.url, it.source, it.sourceGroup, it.attrs, it.headers,
                ChannelGrouping.entryCountry(it.title, it.attrs, it.sourceGroup),
                ChannelGrouping.variantLabel(Channel("", it.title, it.url, source = it.source, quality = ChannelGrouping.detectQuality(it.title))),
                ChannelGrouping.channelId(it.url),
                ChannelGrouping.detectQuality(it.title), ChannelGrouping.isGarbageTitle(it.title))
        })
    }

    @Test
    fun `filtros seguem o pipeline`() {
        val filtered = M3uParser.normalize(parsed, M3uParser.parseFilters(playlist.filters))
        assertEquals(playlist.accepted, filtered.map { it.url })
    }

    private val source = SourceSpec(name = "test", url = "http://x", group = "grp")

    @Test
    fun `parseExtinf extrai atributos e titulo`() {
        val (attrs, title) = M3uParser.parseExtinf(
            """#EXTINF:-1 tvg-id="ch1" tvg-logo="http://logo.png" group-title="News",Globo News"""
        )
        assertEquals("ch1", attrs["tvg-id"])
        assertEquals("http://logo.png", attrs["tvg-logo"])
        assertEquals("News", attrs["group-title"])
        assertEquals("Globo News", title)
    }

    @Test
    fun `parseExtinf sem atributos retorna titulo vazio quando sem virgula`() {
        val (attrs, title) = M3uParser.parseExtinf("#EXTINF:-1")
        assertTrue(attrs.isEmpty())
        assertEquals("", title)
    }

    @Test
    fun `parseExtinf sem prefixo funciona`() {
        val (attrs, title) = M3uParser.parseExtinf("""-1 tvg-name="x",Title""")
        assertEquals("x", attrs["tvg-name"])
        assertEquals("Title", title)
    }

    @Test
    fun `parseExtinf titulo com virgulas mantem tudo apos primeira`() {
        val (_, title) = M3uParser.parseExtinf("""#EXTINF:-1,Canal, Subtitulo""")
        assertEquals("Canal, Subtitulo", title)
    }

    @Test
    fun `parseExtinf ignora virgula dentro de atributo`() {
        val (attrs, title) = M3uParser.parseExtinf(
            """#EXTINF:-1 tvg-id="Ed, Edd y Eddy" group-title="Kids",Channel"""
        )
        assertEquals("Ed, Edd y Eddy", attrs["tvg-id"])
        assertEquals("Channel", title)
    }

    @Test
    fun `parseExtinf reverte aspas e barras escapadas`() {
        val (attrs, title) = M3uParser.parseExtinf(
            """#EXTINF:-1 tvg-name="A \"quoted\" name \\ path",Channel"""
        )
        assertEquals("A \"quoted\" name \\ path", attrs["tvg-name"])
        assertEquals("Channel", title)
    }

    @Test
    fun `parseM3u pareia EXTINF com URL seguinte`() {
        val content = """
            #EXTM3U
            #EXTINF:-1 tvg-id="a",Canal A
            http://stream-a.test/live.m3u8
            #EXTINF:-1 tvg-id="b",Canal B
            http://stream-b.test/live.m3u8
        """.trimIndent()

        val entries = M3uParser.parseM3u(content, source)
        assertEquals(2, entries.size)
        assertEquals("Canal A", entries[0].title)
        assertEquals("http://stream-a.test/live.m3u8", entries[0].url)
        assertEquals("Canal B", entries[1].title)
    }

    @Test
    fun `parseM3u com BOM e quebras de linha CRLF`() {
        val content = "﻿#EXTM3U\r\n#EXTINF:-1,Test\r\nhttp://x.test/stream\r\n"
        val entries = M3uParser.parseM3u(content, source)
        assertEquals(1, entries.size)
        assertEquals("Test", entries[0].title)
    }

    @Test
    fun `parseM3u ignora linhas comeco com cerquilha que nao sao EXTINF`() {
        val content = """
            #EXTM3U
            #EXTINF:-1,Canal
            #EXTGRP:News
            #KODIPROP:key=val
            http://x.test/stream
        """.trimIndent()

        val entries = M3uParser.parseM3u(content, source)
        assertEquals(1, entries.size)
    }

    @Test
    fun `parseM3u titulo derivado de URL quando EXTINF sem virgula`() {
        val content = "#EXTINF:-1\nhttp://x.test/Canal_Sem_Nome.m3u8\n"
        val entries = M3uParser.parseM3u(content, source)
        assertEquals(1, entries.size)
        assertEquals("Canal_Sem_Nome.m3u8", entries[0].title)
    }

    @Test
    fun `parseM3u titulo usa URL sem consulta quando nao ha caminho`() {
        val content = "#EXTINF:-1\nhttps://example.invalid?canal=1\n"
        val entries = M3uParser.parseM3u(content, source)
        assertEquals(1, entries.size)
        assertEquals("https://example.invalid", entries[0].title)
        assertEquals("https-example-invalid", SourcesLoader.parseSources("|https://example.invalid?canal=1").single().name)
    }

    @Test
    fun `parseM3u zera pendingExtinf quando linha nao-URL apos EXTINF`() {
        val content = """
            #EXTINF:-1,Ghost
            not_a_url
            #EXTINF:-1,Real
            http://x.test/live
        """.trimIndent()

        val entries = M3uParser.parseM3u(content, source)
        assertEquals(1, entries.size)
        assertEquals("Real", entries[0].title)
    }

    @Test
    fun `normalize rejeita schemes nao-HTTP`() {
        val entries = listOf(
            entry("http://ok.test/stream", "OK"),
            entry("ftp://bad.test/stream", "FTP"),
            entry("rtmp://bad.test/stream", "RTMP"),
        )
        val out = M3uParser.normalize(entries, emptyList())
        assertEquals(1, out.size)
        assertEquals("http://ok.test/stream", out[0].url)
    }

    @Test
    fun `normalize deduplica por URL`() {
        val entries = listOf(
            entry("http://x.test/stream", "A"),
            entry("http://x.test/stream", "B"),
        )
        val out = M3uParser.normalize(entries, emptyList())
        assertEquals(1, out.size)
    }

    @Test
    fun `normalize bloqueia padroes de placeholder`() {
        val entries = listOf(
            entry("http://example.com/stream", "Test"),
            entry("http://localhost/stream", "Local"),
            entry("http://placeholder.test/stream", "Placeholder"),
            entry("http://x.test/stream", "OK"),
        )
        val out = M3uParser.normalize(entries, emptyList())
        assertEquals(1, out.size)
    }

    @Test
    fun `normalize aplica filtros custom`() {
        val entries = listOf(
            entry("http://x.test/stream", "OK"),
            entry("http://y.test/spam", "Spam"),
        )
        val filters = listOf(Regex("spam", RegexOption.IGNORE_CASE))
        val out = M3uParser.normalize(entries, filters)
        assertEquals(1, out.size)
        assertEquals("OK", out[0].title)
    }

    @Test
    fun `normalize bloqueia token mascarado`() {
        val entries = listOf(
            entry("http://x.test/stream?token=***", "Blocked"),
            entry("http://x.test/stream", "OK"),
        )
        val out = M3uParser.normalize(entries, emptyList())
        assertEquals(1, out.size)
    }

    @Test
    fun `parseFilters le regexes e ignora comentarios`() {
        val text = """
            # comentario
            banner
            ads?.*

            # outro comentario
        """.trimIndent()
        val filters = M3uParser.parseFilters(text)
        assertEquals(2, filters.size)
    }

    @Test
    fun `parseFilters trata regex invalida como literal`() {
        val text = "[invalid"
        val filters = M3uParser.parseFilters(text)
        assertTrue(filters.single().containsMatchIn("Canal [INVALID"))
    }

    private fun entry(url: String, title: String) = Entry(
        source = "test",
        sourceGroup = "grp",
        url = url,
        title = title,
        attrs = emptyMap(),
        rawExtinf = "",
    )
}
