package com.streamworks.android.catalog

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * ATV-22: a montagem no aparelho só chama a regex quando o título pode casar.
 * `grouping_guards.tsv` foi gravado pela versão que rodava todas as regexes; o
 * resultado precisa continuar o mesmo, título por título.
 */
class GroupingGuardsTest {

    @Test
    fun `pular a regex que nao pode casar nao muda titulo, chave, marca nem nome`() {
        val expected = checkNotNull(javaClass.getResourceAsStream("/grouping_guards.tsv"))
            .bufferedReader().readLines()
        assertEquals(expected.joinToString("\n"), titles().map(::row).joinToString("\n"))
    }

    @Test
    fun `atributos do extinf saem iguais sem regex`() {
        fun attrs(line: String) = M3uParser.parseExtinf(line).first
        assertEquals(mapOf("tvg-id" to "a.br", "x" to ""), attrs("""#EXTINF:-1 tvg-id="a.br" x="",Canal"""))
        assertEquals(mapOf("n" to """a"b\c"""), attrs("""#EXTINF:-1 n="a\"b\\c",Canal"""))
        assertEquals(mapOf("b" to "2"), attrs("""#EXTINF:-1 ç="1"b="2",Canal"""))
        assertEquals(mapOf("a" to "x=", "c" to "3"), attrs("""#EXTINF:-1 a="x="c="3",Canal"""))
        assertEquals(emptyMap<String, String>(), attrs("""#EXTINF:-1 a="sem fim"""))
        assertEquals(mapOf("b" to "ok"), attrs("#EXTINF:-1 a=\"a\\\u2028b\"b=\"ok\",TV"))
    }

    @Test
    fun `texto de teste continua bloqueado`() {
        fun kept(title: String, url: String = "http://a.invalid/1") =
            M3uParser.normalize(listOf(Entry("s", "g", url, title, emptyMap(), "")), M3uParser.parseFilters("test\\s*stream\nproibido")).size
        listOf("Test  Stream", "SAMPLESTREAM 1", "Teſt Stream", "Canal Proibido", "Placeholder").forEach { assertEquals(it, 0, kept(it)) }
        assertEquals(0, kept("TV", "http://localhost/1"))
        assertEquals(1, kept("Contest TV", "http://a.invalid/stream/1"))
    }

    private fun titles(): List<String> {
        val names = listOf(
            "ESPN", "ESPN 2", "ESPN Brasil 4", "ESPN 2 Latin America", "Sportv 01", "SporTV 03 Sinal Extra",
            "Dazn 01 Br", "Dazn Sports 2", "Premiere 01 Clubes", "PFC", "Premeire 3", "Band Sports", "BandTV Esportes 2",
            "BR SPORT 3", "X Sports 2", "CazéTV", "Canal+ Ação", "A&E", "Rádio Nova 98.5 FM", "Desempedidos", "Arte 1",
            "FloGrappling Eventos", "MLS 07 Miami vs Orlando", "FIFA Plus", "101 Desimpedidos", "360 TuneBox", "Off",
            "Hard Knocks", "NBA Pass 4", "Fox Sports Argentina", "Star+ 3", "São João TV", "Ação 24h", "TV Ñandú",
            "Alternative Rock", "Salto", "Globo sᴘ", "3 ESPN 2._a0u 2", "TNT Sports 1", "Stingray", "MP3 HDTV",
        )
        val forms = listOf(
            "%s", "%s HD", "%s FHD ALT", "%sHD", "BR: %s", "EN | %s", "%s | PT", "%s US", "%s (H265)", "%s HEVC",
            "%s [ALTER]", "%s ²", "%s 🇧🇷", "☆ %s ᴴᴰ", "  -  %s : ", "%s  4K", "%s • Agora", "%s | Pluto TV | link 2",
            "%s-IXP", "%s\u00a0720p", "Canais | %s", "%s *", "%s 01", "%s.",
        )
        return names.flatMap { name -> forms.map { it.replace("%s", name) } } +
            listOf("", " ", "1", "HD", "BR", "|", "01", "\u0085", "SÃ£o Paulo", "Ã‰ Tudo", "Â", "ã", "٣٤ TV", "Kelvin 2", "TV ٣", "TV ſD", "TV BR\u0085", "TV HEVC\u0085", "TV2\u0085", "𝟙23 FIFA", "TV𝟙HD", "TV𝟙", "TV\u00a0BR")
    }

    private fun row(title: String): String {
        val clean = ChannelGrouping.cleanTitle(title)
        val channel = Channel("id", clean, "http://a.invalid/1", "", "Rádio · BR", "br-main", "HD")
        return listOf(
            title, clean, ChannelGrouping.channelBaseName(clean), ChannelGrouping.channelGroupKey(clean),
            ChannelGrouping.channelEdition(clean), ChannelGrouping.channelBrand(clean),
            ChannelGrouping.channelDisplayName(clean), ChannelGrouping.tidyDisplayName(clean),
            ChannelGrouping.variantLabel(channel), ChannelFamilies.isRadio(clean), ChannelFamilies.isAdult(clean),
            ChannelGrouping.isGarbageTitle(title),
        ).joinToString("\t").replace("\n", "\\n")
    }
}
