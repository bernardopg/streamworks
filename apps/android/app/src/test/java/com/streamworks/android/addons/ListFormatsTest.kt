package com.streamworks.android.addons

import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files
import java.util.zip.GZIPOutputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** ADD-22: formatos de lista além do M3U no aparelho sem servidor. Arquivos sintéticos. */
class ListFormatsTest {
    private val kid = "0a".repeat(16)
    private val key = "f5".repeat(16)
    private val m3u = "#EXTM3U\n#EXTINF:-1 group-title=\"Notícias\" tvg-logo=\"http://img.exemplo.invalid/um.png\",Canal Um\nhttp://live.exemplo.invalid/um.m3u8\n"

    private fun store(): LocalListStore = LocalListStore(Files.createTempDirectory("formatos").toFile()) { 1_000 }

    private fun gzip(bytes: ByteArray): ByteArray = ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(bytes) } }.toByteArray()

    private fun refused(message: String, block: () -> Unit) {
        try {
            block()
            fail("devia recusar: $message")
        } catch (error: AddonContractException) {
            assertTrue("${error.message} não contém $message", message in error.message.orEmpty())
        }
    }

    @Test
    fun formatIsRecognisedByTheStartOfTheFile() {
        assertEquals(ListFormats.GZIP, ListFormats.sniff(gzip("#EXTM3U".toByteArray())))
        assertEquals(ListFormats.PLS, ListFormats.sniff("\uFEFF  [Playlist]\nFile1=x".toByteArray()))
        assertEquals(ListFormats.XSPF, ListFormats.sniff("<?xml version=\"1.0\"?>\n<playlist xmlns=\"x\">".toByteArray()))
        assertEquals(ListFormats.M3U, ListFormats.sniff("<?xml version=\"1.0\"?><tv></tv>".toByteArray()))
        assertEquals(ListFormats.JSON, ListFormats.sniff("  [ {\"name\": \"x\"}]".toByteArray()))
        assertEquals(ListFormats.JSON, ListFormats.sniff("[]".toByteArray()))
        assertEquals(ListFormats.SAIMO, ListFormats.sniff("# comentário\n\ncanal: Um\nfonte: http://x".toByteArray()))
        assertEquals(ListFormats.M3U, ListFormats.sniff(m3u.toByteArray()))
        assertEquals(ListFormats.M3U, ListFormats.sniff(ByteArray(0)))
    }

    @Test
    fun gzipIsOpenedAndBombsAreRefused() {
        val lists = store()
        val info = lists.store("0123456789", gzip(m3u.toByteArray()).inputStream())
        assertEquals(1, info.live)
        // ADD-17: o logo `http` fica; o aparelho permite tráfego em claro.
        assertEquals("http://img.exemplo.invalid/um.png", lists.page("0123456789", "tv").single().logo)
        refused("duas vezes") { lists.store("aaaaaaaaaa", gzip(gzip(m3u.toByteArray())).inputStream()) }
        refused("corrompida") { lists.store("aaaaaaaaaa", (byteArrayOf(0x1f, 0x8b.toByte()) + ByteArray(64)).inputStream()) }
        val bomb = gzip(ByteArray(4 * 1024 * 1024) { '#'.code.toByte() })
        assertTrue(bomb.size < 16 * 1024)
        refused("limite de tamanho ao abrir") { ListFormats.gunzip(bomb.inputStream(), 64 * 1024).readBytes() }
        // Nada do que falhou ficou gravado.
        assertEquals(null, lists.info("aaaaaaaaaa"))
    }

    @Test
    fun xspfTracksBecomeChannelsAndMovies() {
        val xspf = """<?xml version="1.0" encoding="UTF-8"?>
            <playlist version="1" xmlns="http://xspf.org/ns/0/"><trackList>
              <track><location>http://live.exemplo.invalid/um.m3u8</location><title>Canal Um</title><album>Notícias</album><image>https://img.exemplo.invalid/um.png</image></track>
              <track><location>https://vod.exemplo.invalid/movie/u/p/1.mp4</location><creator>Filme Um</creator></track>
              <track><location>file:///etc/passwd</location><title>Local</title></track>
              <track><title>Sem endereço</title></track>
            </trackList></playlist>"""
        val lists = store()
        val info = lists.store("0123456789", xspf.byteInputStream())
        assertEquals(1 to 1, info.live to info.movies)
        val channel = lists.page("0123456789", "tv").single()
        assertEquals(listOf("Canal Um", "Notícias", "https://img.exemplo.invalid/um.png"), listOf(channel.name, channel.group, channel.logo))
        assertEquals("Filme Um", lists.page("0123456789", "movie").single().name)

        refused("DOCTYPE ou entidade") {
            lists.store("aaaaaaaaaa", "<?xml version=\"1.0\"?><!DOCTYPE playlist [<!ENTITY a \"aaaa\">]><playlist><trackList/></playlist>".byteInputStream())
        }
        refused("XML inválido") { lists.store("aaaaaaaaaa", "<playlist><trackList><track>".byteInputStream()) }
        refused("lista XSPF não tem entradas") { lists.store("aaaaaaaaaa", "<playlist><trackList/></playlist>".byteInputStream()) }
    }

    @Test
    fun plsKeepsOrderAndTitles() {
        val pls = "[playlist]\nTitle1=Rádio Um\nFile1=http://radio.exemplo.invalid/um\nFile2=https://radio.exemplo.invalid/dois\nFile3=mms://radio.exemplo.invalid/tres\nVersion=2\n"
        val lists = store()
        lists.store("0123456789", pls.byteInputStream())
        assertEquals(listOf("Rádio Um", "Entrada 2"), lists.page("0123456789", "tv").map { it.name })
        refused("lista PLS não tem entradas") { lists.store("aaaaaaaaaa", "[playlist]\nNumberOfEntries=0\n".byteInputStream()) }
    }

    @Test
    fun jsonRowsBecomeItemsWithHeaders() {
        val json = """[
            {"channel": "Canal Um", "url": "http://live.exemplo.invalid/um.m3u8", "group-title": "Notícias", "referrer": "https://site.exemplo.invalid/", "user_agent": "Player/2"},
            {"name": "Série S01E02", "stream_url": "https://vod.exemplo.invalid/series/u/p/12.mp4"},
            {"name": "Sem URL"}, "texto solto", {"title": "Com espaço", "url": "http://live.exemplo.invalid/com espaço"}
        ]"""
        val lists = store()
        val info = lists.store("0123456789", json.byteInputStream())
        assertEquals(Triple(1, 0, 1), Triple(info.live, info.movies, info.series))
        val channel = lists.page("0123456789", "tv").single()
        assertEquals("Notícias", channel.group)
        assertEquals(mapOf("Referer" to "https://site.exemplo.invalid/", "User-Agent" to "Player/2"), channel.headers)
        refused("lista JSON não tem entradas") { lists.store("aaaaaaaaaa", "[]".byteInputStream()) }
        refused("JSON inválida") { lists.store("aaaaaaaaaa", "[{\"name\": }]".byteInputStream()) }
    }

    // Nos testes do Saimo os hosts são `.net`: `.invalid` é base desligada.
    @Test
    fun saimoChannelsKeepAlternativesHeadersAndClearKeys() {
        val text = """
            # LISTA DE CANAIS
            canal: Canal Um
            categoria: Notícias
            logo: https://img.exemplo.net/um.png
            fonte: https://live.exemplo.net/um/index.m3u8
            qualidade: FHD
            fonte: https://reserva.exemplo.net/um.m3u8
            qualidade: hd
            nome: Reserva
            referer: https://site.exemplo.net/
            agente: Player/2
            fonte: https://live.exemplo.net/um/index.m3u8
            fonte: https://dash.exemplo.net/um.mpd
            chave: ${kid.uppercase()}:$key
            canal: Chave ruim
            fonte: https://dash.exemplo.net/dois.mpd
            chave: 00:11
            canal: Desligado
            fonte: http://desativado.invalid/tres.m3u8
            fonte: rtmp://live.exemplo.net/tres
            linha sem dois pontos
            canal: Canal Dois
            fonte: http://live.exemplo.net/movie/dois.mp4
        """.trimIndent()
        val lists = store()
        val info = lists.store("0123456789", text.byteInputStream())
        assertEquals(2, info.live)
        val (one, two) = lists.page("0123456789", "tv")
        assertEquals(listOf("Canal Um", "Notícias", "Full HD"), listOf(one.name, one.group, one.label))
        // A fonte repetida fica de fora; a reserva leva o nome e os cabeçalhos; a DASH leva a chave.
        assertEquals(
            listOf(
                ListSource("https://reserva.exemplo.net/um.m3u8", "Reserva", mapOf("Referer" to "https://site.exemplo.net/", "User-Agent" to "Player/2")),
                ListSource("https://dash.exemplo.net/um.mpd", "", emptyMap(), mapOf(kid to key)),
            ),
            one.alts,
        )
        assertEquals(3, one.sources.size)
        // Canal do Saimo é canal mesmo com URL de vídeo.
        assertEquals("tv", two.kind)
        assertTrue(two.alts.isEmpty())
    }

    @Test
    fun saimoRadiosGoToTheirOwnGroupAndOldFilesStillRead() {
        val radios = "# nome|endereço|logo\nRádio Um|https://radio.exemplo.net/um|https://img.exemplo.net/r.png\nRádio Dois|http://radio.exemplo.net/dois\nSem endereço\nMorta|http://desativado.invalid/x|\n"
        val items = ListFormats.parseSaimoRadios(radios.lineSequence()).toList()
        assertEquals(listOf("Rádio Um" to "Rádios", "Rádio Dois" to "Rádios"), items.map { it.name to it.group })
        assertEquals("https://img.exemplo.net/r.png", items[0].logo)

        // Lista gravada antes das fontes alternativas (11 campos por linha) continua lendo.
        val root = Files.createTempDirectory("antiga").toFile()
        val dir = File(root, "0123456789").apply { mkdirs() }
        File(dir, "tv.tsv").writeText(listOf("id1", "tv", "Antigo", "Grupo", "", "http://live.exemplo.net/a.ts", "{}", "", "", "", "").joinToString("\t") + "\n")
        val old = LocalListStore(root).page("0123456789", "tv").single()
        assertEquals("Antigo", old.name)
        assertTrue(old.alts.isEmpty() && old.clearKeys.isEmpty() && old.label.isEmpty())
    }

    @Test
    fun kodiClearKeyIsReadFromM3u() {
        val text = "#EXTM3U\n#EXTINF:-1,Com chave\n#KODIPROP:inputstream.adaptive.license_type=org.w3.clearkey\n#KODIPROP:inputstream.adaptive.license_key=$kid:$key\nhttps://dash.exemplo.invalid/a.mpd\n" +
            "#EXTINF:-1,Widevine\n#KODIPROP:inputstream.adaptive.license_type=com.widevine.alpha\n#KODIPROP:inputstream.adaptive.license_key=https://licenca.exemplo.invalid/\nhttps://dash.exemplo.invalid/b.mpd\n"
        val items = LocalListStore.parseM3u(text.lineSequence()).associateBy { it.name }
        assertEquals(mapOf(kid to key), items.getValue("Com chave").clearKeys)
        assertTrue(items.getValue("Widevine").clearKeys.isEmpty())
    }
}
