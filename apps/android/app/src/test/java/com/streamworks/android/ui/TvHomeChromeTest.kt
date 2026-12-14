package com.streamworks.android.ui

import com.streamworks.android.catalog.CatalogSnapshot
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** ATV-16: cabeçalho e placa sem logo na TV; o celular não muda. */
class TvHomeChromeTest {
    private val hour = 3_600_000L
    private val now = 100 * hour
    private val snap = CatalogSnapshot(now - 14 * hour, 61, 47255, emptyList(), emptyMap(), emptyMap())

    @Test
    fun `cabeçalho da TV não tem a linha de contagem e idade`() {
        // Regressão (caixa, 2026-12-13): "47255 canais · 61 fontes · 14h" na tela do sofá.
        assertNull(topBarSubtitle(tv = true, snap = snap, now = now))
    }

    @Test
    fun `cabeçalho do celular continua com contagem e idade`() {
        assertEquals("47255 canais · 61 fontes · 14h", topBarSubtitle(tv = false, snap = snap, now = now))
    }

    @Test
    fun `Conexões mostra a mesma linha nos dois formatos`() {
        assertEquals("47255 canais · 61 fontes · 14h", catalogSummary(snap, now))
        assertEquals(topBarSubtitle(tv = false, snap = snap, now = now), catalogSummary(snap, now))
        assertEquals("47255 canais · 61 fontes · atualizado agora", catalogSummary(snap, snap.builtAt + 60_000))
        assertEquals("47255 canais · 61 fontes · 2d", catalogSummary(snap, snap.builtAt + 50 * hour))
        // Relógio do aparelho atrasado não gera idade negativa.
        assertEquals(" · atualizado agora", relativeAge(now, now - hour))
    }

    @Test
    fun `resumo do catálogo usa singular e some com a idade sem data de montagem`() {
        val one = CatalogSnapshot(now - 2 * hour, 1, 1, emptyList(), emptyMap(), emptyMap())
        assertEquals("1 canal · 1 fonte · 2h", catalogSummary(one, now))
        assertEquals("1 canal · 1 fonte", catalogSummary(one.copy(builtAt = 0), now))
        assertEquals("0 canais · 0 fontes", catalogSummary(one.copy(builtAt = 0, channelCount = 0, sourceCount = 0), now))
        assertEquals("1 canal · 1 fonte", topBarSubtitle(tv = false, snap = one.copy(builtAt = 0), now = now))
    }

    @Test
    fun `placa sem logo na TV é a superfície neutra do tema, igual para todo canal`() {
        // Regressão (caixa, 2026-12-13): placa magenta com "E", "EC", "DC".
        val style = logoPlaceholderStyle(tv = true, fallbackKey = "ESPN")
        assertTrue(style.background.all { it == SW.PlaceholderFill })
        assertEquals(SW.PlaceholderInitials, style.initials)
        assertSame(style, logoPlaceholderStyle(tv = true, fallbackKey = "DISNEYCHANNEL"))
        // Nenhuma cor de marca entra na placa da TV.
        assertTrue(SW.brandGradients.flatten().none { it in style.background })
        // Iniciais discretas: mais apagadas que o texto principal.
        assertNotEquals(SW.TextPrimary, style.initials)
    }

    @Test
    fun `placa sem logo no celular continua com a cor de marca do canal`() {
        for (key in listOf("ESPN", "DISNEYCHANNEL", "CANALDOIS", "")) {
            val style = logoPlaceholderStyle(tv = false, fallbackKey = key)
            assertEquals(SW.brandColors(key), style.background)
            assertEquals(androidx.compose.ui.graphics.Color.White.copy(alpha = 0.92f), style.initials)
            // Uma instância por cor de marca: a escolha não aloca por cartão.
            assertSame(style, logoPlaceholderStyle(tv = false, fallbackKey = key))
        }
    }
}
