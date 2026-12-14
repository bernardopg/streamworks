package com.streamworks.android.ui

import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** ATV-16: o selo "N fontes" e a lista da ficha usam a mesma conta. */
class SourceRowsTest {
    private fun v(id: String, country: String, quality: String, url: String = "https://fixture.invalid/$id.m3u8") =
        ChannelVariant(id = id, title = "Canal Fixture", url = url, source = "fonte-$id", country = country, quality = quality)

    private fun card(vararg variants: ChannelVariant, count: Int = variants.size) = ChannelGroup(
        key = "FIXTURE", display_name = "Canal Fixture", brand = "Fixture",
        variant_count = count, primary = variants.first(), variants = variants.toList(),
    )

    @Test
    fun `quatro fontes da mesma qualidade viram quatro linhas`() {
        // Regressão (caixa, 2026-12-13): o cartão dizia "4 fontes" e a ficha
        // listava só "SD".
        val group = card(v("a", "BR", "SD"), v("b", "BR", "SD"), v("c", "", "SD"), v("d", "AR", "SD"))
        val rows = SourceChoice.sourceRows(group)
        assertEquals(4, rows.size)
        assertEquals(rows.size, SourceChoice.playableCount(group))
        assertEquals("4 fontes", sourcesLabel(SourceChoice.playableCount(group)))
    }

    @Test
    fun `mesma URL conta uma vez e URL vazia não conta`() {
        val a = v("a", "BR", "FHD")
        val repeated = v("a-de-novo", "BR", "HD", url = a.url)
        val blank = v("vazia", "", "SD", url = "")
        val c = v("c", "", "SD")
        // O servidor anunciava 4; o que dá para tocar são 2.
        val group = card(a, repeated, blank, c, count = 4)
        assertEquals(listOf(a, c), SourceChoice.playable(group))
        assertEquals(2, SourceChoice.playableCount(group))
        assertEquals(SourceChoice.playable(group), SourceChoice.sourceRows(group))
    }

    @Test
    fun `as linhas seguem a ordem do card`() {
        val variants = arrayOf(v("br-fhd", "BR", "FHD"), v("br-hd", "BR", "HD"), v("geral", "", "4K"), v("lat", "LATAM", "FHD"))
        assertEquals(variants.toList(), SourceChoice.sourceRows(card(*variants)))
    }

    @Test
    fun `selo e lista batem para qualquer card`() {
        val cards = listOf(
            card(v("a", "BR", "FHD")),
            card(v("a", "BR", "FHD"), v("b", "", "HD")),
            card(v("a", "BR", "FHD"), v("b", "", "HD", url = "https://fixture.invalid/a.m3u8")),
            card(v("a", "", "SD", url = "")),
        )
        for (group in cards) {
            val count = SourceChoice.playableCount(group)
            assertEquals(SourceChoice.playable(group).size, count)
            val rows = SourceChoice.sourceRows(group)
            assertEquals(if (count > 1) count else 0, rows.size)
        }
    }

    @Test
    fun `card de uma fonte não mostra lista`() {
        val only = v("a", "BR", "FHD")
        val group = card(only)
        assertTrue(SourceChoice.sourceRows(group).isEmpty())
        assertEquals(1, SourceChoice.playableCount(group))
        // Sem cópia da lista no caminho comum (um cartão por canal).
        assertSame(group.variants, SourceChoice.playable(group))
        // Duas variantes na mesma URL também são uma fonte só.
        val same = card(only, v("b", "BR", "HD", url = only.url))
        assertTrue(SourceChoice.sourceRows(same).isEmpty())
        assertEquals("1 fonte", sourcesLabel(SourceChoice.playableCount(same)))
    }

    @Test
    fun `card sem fonte tocável ainda conta a principal`() {
        val blank = v("a", "", "SD", url = "")
        assertEquals(listOf(blank), SourceChoice.playable(card(blank)))
        assertEquals(1, SourceChoice.playableCount(card(blank, v("b", "", "SD", url = " "))))
    }

    @Test
    fun `linha da fonte tem código do país, qualidade e Fonte N`() {
        val sources = listOf(v("a", "BR", "FHD"), v("b", "", "HD"), v("c", "latam", "SD"), v("d", "ar", ""))
        assertEquals("BR · FHD · Fonte 1", SourceChoice.rowLabel(sources, sources[0]))
        // Sem edição declarada, a linha começa na qualidade.
        assertEquals("HD · Fonte 2", SourceChoice.rowLabel(sources, sources[1]))
        assertEquals("LATAM · SD · Fonte 3", SourceChoice.rowLabel(sources, sources[2]))
        assertEquals("AR · Fonte 4", SourceChoice.rowLabel(sources, sources[3]))
        assertEquals(listOf("BR", "FHD", "Fonte 1"), SourceChoice.rowParts(sources, sources[0]))
        // O nome é o mesmo do player ("Fonte N"), nunca o id da fonte do pipeline.
        assertEquals(variantName(sources, sources[2]), SourceChoice.rowParts(sources, sources[2]).last())
        assertTrue(sources.none { SourceChoice.rowLabel(sources, it).contains("fonte-") })
    }

    @Test
    fun `contagem não depende do tamanho do card`() {
        // Poucas fontes: comparação par a par. Muitas: conjunto. Mesmo número.
        for (size in listOf(2, 24, 25, 60)) {
            val unique = (0 until size).map { v("u$it", "BR", "HD") }
            val withRepeats = unique + unique.take(size / 2).map { it.copy(id = it.id + "-rep") } + v("vazia", "", "SD", url = "")
            val group = card(*withRepeats.toTypedArray())
            assertEquals(size, SourceChoice.playableCount(group))
            assertEquals(unique, SourceChoice.playable(group))
        }
    }

    @Test
    fun `player toca e troca só entre fontes tocáveis`() {
        val blank = v("vazia", "BR", "FHD", url = "")
        val a = v("a", "BR", "FHD")
        val again = v("a-de-novo", "BR", "FHD", url = a.url)
        val b = v("b", "BR", "HD")
        val group = card(blank, a, again, b)
        // "Assistir" nunca abre a URL vazia, mesmo ela sendo a principal.
        assertEquals(a.url, firstSourceToPlay(group, emptySet()).url)
        assertEquals(b.url, firstSourceToPlay(group, setOf(a.url)).url)
        // Tudo denunciado: toca a primeira tocável, não a vazia.
        assertEquals(a.url, firstSourceToPlay(group, setOf(a.url, b.url)).url)
        // A queda automática não repete a mesma URL nem anda em círculo.
        assertEquals(b.url, nextVariantUrl(group, a.url))
        assertEquals(null, nextVariantUrl(group, b.url))
        assertEquals(b.url, SourceChoice.pick(group, "BR", "HD")?.url)
        assertEquals(a.url, SourceChoice.pick(group, "BR", "FHD")?.url)
    }

    @Test
    fun `edição da linha é só sigla de 2 a 5 letras maiúsculas`() {
        assertEquals("BR", SourceChoice.editionCode(" br "))
        assertEquals("LATAM", SourceChoice.editionCode("LATAM"))
        for (bad in listOf("", "B", "BRASIL", "B1", "\uD83C\uDDE7\uD83C\uDDF7", "BR \uD83C\uDDE7\uD83C\uDDF7", "\u00C7A", "b-r")) {
            assertEquals(bad, null, SourceChoice.editionCode(bad))
        }
        val flagged = v("x", "\uD83C\uDDE7\uD83C\uDDF7", "HD")
        assertEquals("HD · Fonte 1", SourceChoice.rowLabel(listOf(flagged), flagged))
    }

    @Test
    fun `linha da fonte não tem emoji nem bandeira`() {
        val sources = listOf(v("a", "BR", "FHD"), v("b", "US", "4K"), v("c", "", "SD"))
        for (source in sources) {
            val label = SourceChoice.rowLabel(sources, source)
            assertTrue(label, label.all { it.isLetterOrDigit() && it.code < 0x80 || it == ' ' || it == '·' })
        }
    }
}
