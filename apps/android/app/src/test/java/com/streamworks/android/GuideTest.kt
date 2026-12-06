package com.streamworks.android

import android.view.KeyEvent
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.GuideEnvelope
import com.streamworks.android.data.GuideInfo
import com.streamworks.android.data.GuideProgramme
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.formatClock
import com.streamworks.android.data.guideIds
import com.streamworks.android.data.pickGuide
import com.streamworks.android.data.programmeProgress
import com.streamworks.android.data.programmeWindow
import com.streamworks.android.ui.PlayerKeyAction
import com.streamworks.android.ui.channelInfoLine
import com.streamworks.android.ui.guideStatusText
import com.streamworks.android.ui.playerKeyAction
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.TimeZone
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Painel do canal com guia (ATV-06): teclas, pedido ao servidor e textos. Dados sintéticos. */
class GuideTest {
    private fun variant(id: String, tvg: String) =
        ChannelVariant(id = id, title = id, url = "https://fixture.invalid/$id.m3u8", source = "s", quality = "HD", tvg_id = tvg)

    private fun group(vararg tvgIds: String): ChannelGroup {
        val variants = tvgIds.mapIndexed { index, tvg -> variant("v$index", tvg) }
        return ChannelGroup(key = "canal", display_name = "Canal Fixture", brand = "", group = "Notícias", primary = variants.first(), variants = variants)
    }

    @Test
    fun infoAndGuideKeysOpenThePanelEvenWhileNavigatingTheControls() {
        for (code in listOf(KeyEvent.KEYCODE_INFO, KeyEvent.KEYCODE_GUIDE)) {
            for (navigating in listOf(false, true)) {
                assertEquals(PlayerKeyAction.OPEN_INFO, playerKeyAction(code, navigating, seekable = true, canZap = true))
            }
        }
        // MENU continua nos ajustes: as duas teclas não se confundem.
        assertEquals(PlayerKeyAction.OPEN_SETTINGS, playerKeyAction(KeyEvent.KEYCODE_MENU, false, seekable = false, canZap = false))
    }

    @Test
    fun guideIdsAreDistinctTrimmedAndBounded() {
        assertEquals(listOf("Canal.br", "outro.br"), guideIds(group("Canal.br", " canal.BR ", "", "outro.br")))
        // Vírgula e espaço quebrariam a lista `ids=a,b` do servidor.
        assertTrue(guideIds(group("a,b", "com espaço", "x".repeat(129))).isEmpty())
        assertEquals(8, guideIds(group(*Array(20) { "id$it" })).size)
    }

    @Test
    fun pickGuideFollowsRequestOrderAndIgnoresCase() {
        val now = GuideProgramme("Jornal", 100, 200)
        val envelope = GuideEnvelope(ok = true, ready = true, guide = mapOf("B.br" to GuideEntry(now = now), "c.br" to GuideEntry(next = now)))
        assertEquals(GuideInfo.Found(GuideEntry(now = now)), pickGuide(envelope, listOf("a.br", "b.BR", "c.br")))
        assertEquals(GuideInfo.Empty, pickGuide(envelope, listOf("a.br")))
        // Entrada vazia não conta como programa.
        assertEquals(GuideInfo.Empty, pickGuide(envelope.copy(guide = mapOf("a.br" to GuideEntry())), listOf("a.br")))
        // Índice ainda em montagem no servidor: é "aguarde", não "sem programação".
        assertEquals(GuideInfo.Preparing, pickGuide(GuideEnvelope(ok = true, ready = false, loading = true), listOf("a.br")))
    }

    @Test
    fun progressAndClockHandleBrokenTimes() {
        val programme = GuideProgramme("Jornal", start = 1_000, stop = 2_000)
        assertEquals(0.25f, programmeProgress(programme, 1_250), 0.0001f)
        assertEquals(0f, programmeProgress(programme, 500), 0f)
        assertEquals(1f, programmeProgress(programme, 9_999), 0f)
        assertEquals(0f, programmeProgress(GuideProgramme("x", 2_000, 2_000), 2_000), 0f)
        assertEquals(0f, programmeProgress(GuideProgramme("x", 3_000, 2_000), 2_500), 0f)
        val zone = TimeZone.getTimeZone("America/Sao_Paulo")
        // 2026-12-06 21:05:00 -03 = 1796601900
        assertEquals("21:05", formatClock(1_796_601_900, zone))
        assertEquals("21:05 – 22:00", programmeWindow(GuideProgramme("x", 1_796_601_900, 1_796_605_200), zone))
        // Outro fuso, para o teste não depender do fuso da máquina.
        assertEquals("00:05", formatClock(1_796_601_900, TimeZone.getTimeZone("UTC")))
    }

    @Test
    fun panelTextsOmitWhatIsMissing() {
        val g = group("a.br")
        assertEquals("Notícias  ·  HD  ·  Fonte 2  ·  canal 3 de 40", channelInfoLine(g, "HD", "Fonte 2", 2 to 40))
        assertEquals("Notícias", channelInfoLine(g, "", null, null))
        assertEquals("Carregando o guia…", guideStatusText(null))
        assertNull(guideStatusText(GuideInfo.Unavailable))
        assertNull(guideStatusText(GuideInfo.Found(GuideEntry())))
        assertEquals("Sem programação para este canal.", guideStatusText(GuideInfo.Empty))
        assertTrue(guideStatusText(GuideInfo.Preparing)!!.contains("montando o guia"))
        assertEquals("falhou", guideStatusText(GuideInfo.Failed("falhou")))
    }

    @Test
    fun clientSendsIdsWithBearerAndRejectsBadIdsBeforeTheNetwork() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        var query = ""
        var bearer: String? = null
        var hits = 0
        var body = """{"ok":true,"ready":true,"loading":false,"built_at":1,"channels":2,"errors":[],
            "guide":{"a.br":{"now":{"title":"Jornal","start":100,"stop":200,"description":"Resumo"},"next":{"title":"Filme","start":200,"stop":300}}}}"""
        server.createContext("/") { exchange ->
            hits++
            query = exchange.requestURI.rawQuery.orEmpty()
            bearer = exchange.requestHeaders.getFirst("Authorization")
            val payload = body.toByteArray()
            exchange.sendResponseHeaders(200, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}") { "device-token" }
            val envelope = api.guide(listOf("a.br", "b.br"))
            assertEquals("ids=a.br%2Cb.br", query)
            assertEquals("Bearer device-token", bearer)
            assertEquals("Jornal", envelope.guide.getValue("a.br").now!!.title)
            assertEquals("Resumo", envelope.guide.getValue("a.br").now!!.description)
            assertEquals(200L, envelope.guide.getValue("a.br").next!!.start)
            val before = hits
            for (bad in listOf(emptyList(), listOf("a,b"), listOf(" "), listOf("x".repeat(129)), List(201) { "id$it" })) {
                assertTrue(runCatching { api.guide(bad) }.isFailure)
            }
            assertEquals("pedido inválido não pode chegar à rede", before, hits)
            body = """{"ok":false,"error":"credencial de catalogo ausente"}"""
            assertTrue(runCatching { api.guide(listOf("a.br")) }.isFailure)
        } finally { server.stop(0) }
    }
}
