package com.streamworks.android

import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelFamilies
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelGrouping
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ChannelGroupingTest {

    @Test
    fun `channelId gera hash MD5 de 12 hex chars`() {
        val id = ChannelGrouping.channelId("http://stream.test/live")
        assertEquals(12, id.length)
        assertTrue(id.all { it in "0123456789abcdef" })
    }

    /** Favoritos e recentes guardam este id: o valor não pode mudar. */
    @Test
    fun `channelId é o começo do MD5 da url`() {
        assertEquals("bb77499fade7", ChannelGrouping.channelId("http://stream.test/live"))
        assertEquals("544ecec2ad3d", ChannelGrouping.channelId("http://stream.test/canção.m3u8"))
        assertEquals("1777e35b4dd3", ChannelGrouping.channelId("https://fixture.invalid/0"))
        assertEquals("e371eb4fa114", ChannelGrouping.channelId("https://fixture.invalid/7"))
    }

    @Test
    fun `cleanTitle troca mojibake e versalete e preserva título ASCII`() {
        assertEquals("Canção TV", ChannelGrouping.cleanTitle("CanÃ§Ã£o TV"))
        assertEquals("Globo SP", ChannelGrouping.cleanTitle("Globo sᴘ").uppercase().replace("GLOBO", "Globo"))
        assertEquals("ESPN 2 HD", ChannelGrouping.cleanTitle("ESPN 2 HD"))
    }

    @Test
    fun `channelId é deterministico`() {
        val id1 = ChannelGrouping.channelId("http://stream.test/live")
        val id2 = ChannelGrouping.channelId("http://stream.test/live")
        assertEquals(id1, id2)
    }

    @Test
    fun `isGarbageTitle detecta contaminação por User-Agent`() {
        assertTrue(ChannelGrouping.isGarbageTitle("Canal chrome/149.0 Safari"))
        assertTrue(ChannelGrouping.isGarbageTitle("Canal tvg-id=abc"))
        assertTrue(ChannelGrouping.isGarbageTitle("Canal mozilla/5.0 gecko)"))
    }

    @Test
    fun `isGarbageTitle detecta titulo excessivamente longo`() {
        assertTrue(ChannelGrouping.isGarbageTitle("x".repeat(300)))
    }

    @Test
    fun `isGarbageTitle aceita titulo normal`() {
        assertFalse(ChannelGrouping.isGarbageTitle("Globo News"))
    }

    @Test
    fun `cleanTitle remove bullet e categoria pos-fixada`() {
        val cleaned = ChannelGrouping.cleanTitle("Globo News • categoria • br-main")
        assertEquals("Globo News", cleaned)
    }

    @Test
    fun `cleanTitle remove pipe com country code`() {
        val cleaned = ChannelGrouping.cleanTitle("Channel BR | US")
        assertEquals("Channel BR", cleaned)
    }

    @Test
    fun `cleanTitle remove sufixo HEVC`() {
        val cleaned = ChannelGrouping.cleanTitle("Canal HD (HEVC)")
        assertEquals("Canal HD", cleaned)
    }

    @Test
    fun `cleanTitle remove sufixo H265`() {
        val cleaned = ChannelGrouping.cleanTitle("Canal (H.265)")
        assertEquals("Canal", cleaned)
    }

    @Test
    fun `cleanTitle normaliza espacos multiplos`() {
        val cleaned = ChannelGrouping.cleanTitle("Canal    com     espacos")
        assertEquals("Canal com espacos", cleaned)
    }

    @Test
    fun `detectQuality identifica 4K`() {
        assertEquals("4K", ChannelGrouping.detectQuality("Canal 4K"))
        assertEquals("4K", ChannelGrouping.detectQuality("Canal UHD"))
        assertEquals("4K", ChannelGrouping.detectQuality("Canal 2160p"))
    }

    @Test
    fun `detectQuality identifica FHD`() {
        assertEquals("FHD", ChannelGrouping.detectQuality("Canal FHD"))
        assertEquals("FHD", ChannelGrouping.detectQuality("Canal 1080"))
    }

    @Test
    fun `detectQuality identifica HD`() {
        assertEquals("HD", ChannelGrouping.detectQuality("Canal HD"))
        assertEquals("HD", ChannelGrouping.detectQuality("Canal 720p"))
    }

    @Test
    fun `detectQuality default SD`() {
        assertEquals("SD", ChannelGrouping.detectQuality("Canal"))
    }

    @Test
    fun `channelBaseName remove qualidade e tags`() {
        val base = ChannelGrouping.channelBaseName("Globo HD [ALTER]")
        assertEquals("GLOBO", base)
    }

    @Test
    fun `channelBaseName preserva numero do canal`() {
        val base = ChannelGrouping.channelBaseName("Globo 5 HD")
        assertTrue(base.contains("5"))
    }

    @Test
    fun `channelBrand remove numero final`() {
        val brand = ChannelGrouping.channelBrand("Globo 5")
        assertEquals("GLOBO", brand)
    }

    @Test
    fun `channelDisplayName preserva acentos`() {
        val display = ChannelGrouping.channelDisplayName("São Paulo HD")
        assertTrue(display.contains("São Paulo"))
    }

    @Test
    fun `variantLabel inclui qualidade e fonte`() {
        val ch = Channel(
            id = "abc",
            title = "Globo HD [ALTER]",
            url = "http://x",
            quality = "HD",
            source = "rsrch40-alice-tv-m3u",
        )
        // HUB-09: o nome técnico da fonte vira nome legível.
        assertEquals("HD · Alice TV [ALTER]", ChannelGrouping.variantLabel(ch))
    }

    @Test
    fun `nome legivel da fonte igual ao do servidor e do Hub`() {
        var dir: File? = File("").absoluteFile
        var fixture: File? = null
        while (dir != null && fixture == null) {
            val candidate = File(dir, "tests/fixtures/source_names.json")
            if (candidate.isFile) fixture = candidate
            dir = dir.parentFile
        }
        assertNotNull("fixture de nomes de fonte não encontrada", fixture)
        val cases = Json.parseToJsonElement(fixture!!.readText()).jsonObject.getValue("cases").jsonArray
        assertTrue(cases.size > 10)
        for (element in cases) {
            val case = element.jsonObject
            val slug = case.getValue("slug").jsonPrimitive.content
            assertEquals(slug, case.getValue("name").jsonPrimitive.content, ChannelGrouping.friendlySourceName(slug))
        }
    }

    @Test
    fun `buildChannelGroups agrupa por nome-base`() {
        val channels = listOf(
            Channel(id = "1", title = "Globo HD", url = "http://a", quality = "HD", source = "s1"),
            Channel(id = "2", title = "Globo FHD", url = "http://b", quality = "FHD", source = "s2"),
            Channel(id = "3", title = "SBT", url = "http://c", quality = "SD", source = "s1"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals(2, groups.size)
        val globo = groups.find { it.display_name.contains("Globo") }
        assertNotNull(globo)
        assertEquals(2, globo!!.variant_count)
    }

    @Test
    fun `buildChannelGroups ordena variantes por qualidade descendente`() {
        val channels = listOf(
            Channel(id = "1", title = "X SD", url = "http://a", quality = "SD", source = "s1"),
            Channel(id = "2", title = "X FHD", url = "http://b", quality = "FHD", source = "s2"),
            Channel(id = "3", title = "X HD", url = "http://c", quality = "HD", source = "s3"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals(listOf("FHD", "HD", "SD"), groups[0].variants.map { it.quality })
    }

    @Test
    fun `buildChannelGroups deduplica URLs iguais`() {
        val channels = listOf(
            Channel(id = "1", title = "X", url = "http://dup", source = "s1"),
            Channel(id = "2", title = "X", url = "http://dup", source = "s2"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals(1, groups[0].variant_count)
    }

    @Test
    fun `buildChannelGroups herda logo do primeiro com logo`() {
        val channels = listOf(
            Channel(id = "1", title = "X", url = "http://a", logo = "", source = "s1"),
            Channel(id = "2", title = "X", url = "http://b", logo = "http://logo.png", source = "s2"),
        )
        val groups = ChannelGrouping.buildChannelGroups(channels)
        assertEquals("http://logo.png", groups[0].logo)
    }

    // ---- Paridade com control_room_server.py -------------------------------
    // Os casos abaixo espelham tests/test_channel_groups.py. O catálogo local do
    // Android agrupa sozinho (Categorizer), então divergir do backend faria o
    // mesmo canal render cards diferentes em cada plataforma.

    @Test
    fun `channelGroupKey cola espacos e ignora pontuacao decorativa`() {
        // CazéTV só existe no Brasil: a chave já nasce com a edição BR.
        assertEquals("CAZETV", ChannelGrouping.channelGroupKey("Cazé TV FHD"))
        assertEquals("CAZETV", ChannelGrouping.channelGroupKey("CazeTV"))
        assertEquals("BR", ChannelGrouping.channelEdition("CazeTV"))
        assertEquals("CANALGOAT", ChannelGrouping.channelGroupKey("Canal Goat!"))
        // "SPORT TV" continua distinto de "SPORTV".
        assertEquals("SPORTTV", ChannelGrouping.channelGroupKey("Sport TV HD"))
        assertEquals("SPORTV", ChannelGrouping.channelGroupKey("SporTV HD"))
        // `+` e `&` sobrevivem: distinguem canais de verdade.
        assertEquals("METV+", ChannelGrouping.channelGroupKey("MeTV+ HD"))
    }

    @Test
    fun `numero com zero a esquerda casa com a grafia sem zero`() {
        assertEquals(
            ChannelGrouping.channelGroupKey("SPORTV HD"),
            ChannelGrouping.channelGroupKey("Sportv 01 UHD"),
        )
        assertEquals(
            ChannelGrouping.channelGroupKey("SPORTV 2 HD"),
            ChannelGrouping.channelGroupKey("Sportv 02 FHD"),
        )
        assertEquals("Sportv", ChannelGrouping.channelDisplayName("Sportv 01 UHD"))
        // Número sem zero continua identificando outro canal.
        assertEquals("ARTE 1", ChannelGrouping.channelBaseName("Arte 1 HD"))
    }

    @Test
    fun `apelidos do Premiere Clubes caem num grupo so`() {
        val aliases = listOf(
            "Premiere Clubes 4K",
            "Premiere 1 HD²",
            "Premiere 01 Clubes FHD",
            "Premiere FC HD",
        ).map { ChannelGrouping.channelGroupKey(it) }.toSet()
        assertEquals(1, aliases.size)
        assertEquals(
            ChannelGrouping.channelGroupKey("PREMIERE 2 FHD"),
            ChannelGrouping.channelGroupKey("Premiere 02 Clubes SD"),
        )
        // Sem número nem sufixo não dá para afirmar que é o canal 1.
        assertNotEquals(
            ChannelGrouping.channelGroupKey("Premiere Clubes HD"),
            ChannelGrouping.channelGroupKey("Premiere HD"),
        )
        // Marcas vizinhas continuam intactas.
        assertEquals("UNIVERSALPREMIERE", ChannelGrouping.channelGroupKey("Universal Premiere HD"))
        assertEquals("PREMIEREMOSAICO", ChannelGrouping.channelGroupKey("PREMIERE MOSAICO"))
        assertEquals("PREMIERE", ChannelGrouping.channelBrand("Premiere FC HD"))
    }

    @Test
    fun `grafias do Band Sports compartilham grupo e marca`() {
        assertEquals(
            ChannelGrouping.channelGroupKey("BandSports HD"),
            ChannelGrouping.channelGroupKey("Band Sports HD"),
        )
        assertEquals("BAND SPORTS", ChannelGrouping.channelBrand("Band Esporte HD"))
    }

    @Test
    fun `pais separa a edicao mas nao a marca`() {
        assertEquals("ESPN", ChannelGrouping.channelBrand("BR: ESPN 2 HD"))
        assertEquals("ESPN 2", ChannelGrouping.channelDisplayName("BR: ESPN 2 HD"))
        // Um card por canal: o país é a edição da fonte.
        assertEquals(
            ChannelGrouping.channelGroupKey("ESPN 2 HD"),
            ChannelGrouping.channelGroupKey("BR: ESPN 2 HD"),
        )
        assertEquals("BR", ChannelGrouping.channelEdition("BR: ESPN 2 HD"))
        // Sufixo de país descreve a mesma edição que o prefixo.
        assertEquals("DAZN", ChannelGrouping.channelBrand("Dazn 01 Br HD"))
        assertEquals("Dazn", ChannelGrouping.channelDisplayName("Dazn 01 Br HD"))
        assertEquals(
            ChannelGrouping.channelGroupKey("BR: Dazn 2"),
            ChannelGrouping.channelGroupKey("Dazn 02 Br HD"),
        )
        // Edições de países diferentes dividem o card; o DAZN é sempre Brasil.
        assertEquals(
            ChannelGrouping.channelGroupKey("Canal 5 MX"),
            ChannelGrouping.channelGroupKey("Canal 5 CO"),
        )
        assertEquals("MX", ChannelGrouping.channelEdition("Canal 5 MX"))
        assertEquals(
            ChannelGrouping.channelGroupKey("Dazn 01 Pt HD"),
            ChannelGrouping.channelGroupKey("Dazn 01 Br HD"),
        )
        // Nome por extenso é nome, não país.
        assertEquals("" to "TV Brasil", ChannelGrouping.splitCountrySuffix("TV Brasil"))
        assertEquals("" to "RTP Portugal", ChannelGrouping.splitCountrySuffix("RTP Portugal"))
    }

    @Test
    fun `carimbo antes da barra nao orfana o canal da marca`() {
        assertEquals(
            ChannelGrouping.channelGroupKey("ESPN HD"),
            ChannelGrouping.channelGroupKey("MIXER | ESPN"),
        )
        assertEquals("PLAY TV", ChannelGrouping.channelBrand("EN | Play TV"))
        // Carimbo que é país vira país em vez de ser descartado.
        assertEquals(
            ChannelGrouping.channelGroupKey("AR: SEE TV"),
            ChannelGrouping.channelGroupKey("AR | SEE TV"),
        )
        // Sentido oposto: nome + país. Cortar deixaria o grupo "CL".
        assertEquals("" to "ADN | CL", ChannelGrouping.splitPipePrefix("ADN | CL"))
        // Prefixo com pontuação não é carimbo.
        assertEquals("" to "24/7 | Friends", ChannelGrouping.splitPipePrefix("24/7 | Friends"))
    }

    @Test
    fun `canal 1 com e sem zero a esquerda vira um card so`() {
        val channels = listOf(
            Channel(id = "1", title = "Canal Goat 01 HD", url = "http://a1", source = "a"),
            Channel(id = "2", title = "Canal Goat 02 HD", url = "http://a2", source = "a"),
            Channel(id = "3", title = "Canal Goat 1", url = "http://b1", source = "b"),
            Channel(id = "4", title = "Canal Goat 2", url = "http://b2", source = "b"),
            // Controle: sem grafia "Arte 0N", "Arte 1" é nome próprio.
            Channel(id = "5", title = "Arte HD", url = "http://a3", source = "a"),
            Channel(id = "6", title = "Arte 1 HD", url = "http://a4", source = "a"),
        )
        val aliases = ChannelGrouping.firstChannelAliases(channels)
        assertEquals(mapOf("CANALGOAT1" to "CANALGOAT"), aliases)
        val groups = ChannelGrouping.buildChannelGroups(channels, aliases)
            .associateBy({ it.key }, { g -> g.variants.map { it.title }.sorted() })
        assertEquals(listOf("Canal Goat 01 HD", "Canal Goat 1"), groups["CANALGOAT"])
        assertEquals(listOf("Canal Goat 02 HD", "Canal Goat 2"), groups["CANALGOAT2"])
        assertEquals(listOf("Arte HD"), groups["ARTE"])
        assertEquals(listOf("Arte 1 HD"), groups["ARTE1"])
    }

    /**
     * Paridade com o produtor: o veredito de `control_room_server.py` para uma
     * amostra do catálogo real (428 títulos) mais os casos-limite conhecidos.
     *
     * O catálogo local do Android agrupa sozinho, então uma correção aplicada
     * só no backend faria o mesmo canal render cards diferentes em cada
     * plataforma. Regenerar a fixture:
     * `.venv/bin/python tools/gen_grouping_parity_fixture.py`.
     */
    @Test
    fun `agrupamento concorda com o backend em todo o catalogo de amostra`() {
        var dir: File? = File("").absoluteFile
        var fixture: File? = null
        while (dir != null && fixture == null) {
            val candidate = File(dir, "tests/fixtures/channel_grouping_parity.json")
            if (candidate.isFile) fixture = candidate
            dir = dir.parentFile
        }
        assertNotNull("fixture de paridade não encontrada", fixture)

        val cases = Json.parseToJsonElement(fixture!!.readText())
            .jsonObject.getValue("cases").jsonArray
        assertTrue("fixture vazia ou truncada", cases.size > 300)

        val divergences = mutableListOf<String>()
        for (element in cases) {
            val case = element.jsonObject
            fun field(name: String) = case.getValue(name).jsonPrimitive.content
            val title = field("title")
            // `cleanTitle` já roda no parser; a fixture guarda o resultado dele
            // para o port não ser cobrado por uma diferença de etapa anterior.
            val clean = field("clean_title")
            val checks = listOf(
                Triple("clean_title", ChannelGrouping.cleanTitle(title), clean),
                Triple("group_key", ChannelGrouping.channelGroupKey(clean), field("group_key")),
                Triple("edition", ChannelGrouping.channelEdition(clean), field("edition")),
                Triple("base_name", ChannelGrouping.channelBaseName(clean), field("base_name")),
                Triple("brand", ChannelGrouping.channelBrand(clean), field("brand")),
                Triple(
                    "display_name",
                    ChannelGrouping.channelDisplayName(clean),
                    field("display_name"),
                ),
                Triple(
                    "family",
                    ChannelFamilies.familyForKey(field("group_key"))?.id.orEmpty(),
                    field("family"),
                ),
                Triple(
                    "card_name",
                    ChannelGrouping.pickDisplayName(listOf(field("display_name"))),
                    field("card_name"),
                ),
            )
            for ((field, actual, expected) in checks) {
                if (actual != expected) {
                    divergences += "$title | $field: kotlin=<$actual> python=<$expected>"
                }
            }
        }
        // CAT-08: grupo com várias grafias mostra o mesmo nome de card do Hub.
        val groups = Json.parseToJsonElement(fixture.readText())
            .jsonObject.getValue("groups").jsonArray
        assertTrue("fixture sem grupos", groups.size >= 10)
        for (element in groups) {
            val group = element.jsonObject
            val titles = group.getValue("titles").jsonArray.map { it.jsonPrimitive.content }
            val expected = group.getValue("card_name").jsonPrimitive.content
            val names = titles.map { ChannelGrouping.channelDisplayName(ChannelGrouping.cleanTitle(it)) }
            val actual = ChannelGrouping.pickDisplayName(names)
            if (actual != expected) divergences += "$titles | card_name: kotlin=<$actual> python=<$expected>"
            // O mesmo nome sai do agrupamento de verdade.
            val built = ChannelGrouping.buildChannelGroups(
                titles.mapIndexed { i, t ->
                    Channel(id = "$i", title = ChannelGrouping.cleanTitle(t), url = "http://g/$i")
                },
            )
            val card = built.firstOrNull { it.key == group.getValue("group_key").jsonPrimitive.content }
            if (card != null && card.display_name != expected) {
                divergences += "$titles | buildChannelGroups: kotlin=<${card.display_name}> python=<$expected>"
            }
        }
        assertEquals(
            "divergências entre ChannelGrouping.kt e control_room_server.py:\n" +
                divergences.joinToString("\n"),
            emptyList<String>(),
            divergences,
        )
    }

    @Test
    fun `familia brasileira sem pais vira edicao BR`() {
        fun ch(title: String, url: String) =
            Channel(id = url, title = ChannelGrouping.cleanTitle(title), url = url)
        val groups = ChannelGrouping.buildChannelGroups(
            listOf(ch("PREMIERE 5 FHD", "http://p5"), ch("ESPN 2", "http://e2")),
        ).associateBy { it.key }
        assertEquals(listOf("BR"), groups.getValue("PREMIERE5").countries)
        assertEquals(listOf(""), groups.getValue("ESPN2").countries)
    }

    @Test
    fun `radio homonima ganha card proprio e marca RADIO`() {
        fun ch(title: String, url: String, group: String = "") =
            Channel(id = url, title = ChannelGrouping.cleanTitle(title), url = url, group = group)
        val groups = ChannelGrouping.buildChannelGroups(
            listOf(
                ch("ESPN HD", "http://tv"),
                ch("ESPN", "http://radio", group = "Radio · United States"),
            ),
        ).associateBy { it.key }
        assertEquals(setOf("ESPN", "RADIOESPN"), groups.keys)
        assertEquals("Rádio ESPN", groups.getValue("RADIOESPN").display_name)
        assertEquals("RADIO", groups.getValue("RADIOESPN").brand)
        assertEquals("ESPN", groups.getValue("ESPN").brand)
    }

    private fun tv(title: String, url: String, quality: String = "HD", country: String = "") =
        Channel(id = url, title = ChannelGrouping.cleanTitle(title), url = url, quality = quality, country = country)

    @Test
    fun `cada pais tem o seu card e fragmentos do provedor ficam no do canal`() {
        val groups = ChannelGrouping.buildChannelGroups(
            listOf(
                tv("ESPN 2 Latin America", "http://lat", "FHD"),
                tv("ESPN 2", "http://sem"),
                tv("BR: ESPN 2", "http://br"),
                tv("ESPN 2 FHD", "http://br2", "FHD", country = "BR"),
                tv("US: ESPN 2", "http://us", "FHD"),
                tv("3 ESPN 2._a0u 2", "http://lixo", "SD"),
                tv("ESPN 2-IXP", "http://ixp", "SD"),
            ),
        ).associateBy { it.key }
        assertEquals(setOf("ESPN2", "ESPN2@US", "ESPN2@LATAM", "ESPN2@ZZ"), groups.keys)
        // A queda automática percorre as variantes: nenhuma de outro país.
        assertEquals(listOf("http://br2", "http://br"), groups.getValue("ESPN2").variants.map { it.url })
        assertEquals(listOf("http://us"), groups.getValue("ESPN2@US").variants.map { it.url })
        assertEquals(3, groups.getValue("ESPN2@ZZ").variant_count)
        for (card in groups.values) assertEquals(listOf(card.country), card.countries)
        assertEquals("BR", groups.getValue("ESPN2").country)
        assertEquals("US", groups.getValue("ESPN2@US").country)
        assertEquals("ESPN 2", ChannelGrouping.stripProviderNoise("3 ESPN 2._a0u 2"))
        assertEquals("5 Kids", ChannelGrouping.stripProviderNoise("5 Kids"))
        assertEquals("ESPN 5 HD", ChannelGrouping.stripProviderNoise("ESPN 5HD"))
        assertEquals(3, ChannelGrouping.editionRank("AR"))
    }

    @Test
    fun `card sem pais so leva ZZ quando existe o brasileiro no catalogo inteiro`() {
        val unknown = tv("ESPN 2", "http://sem")
        val american = tv("US: ESPN 2", "http://us")
        assertEquals(listOf("ESPN2", "ESPN2@US"), ChannelGrouping.buildChannelGroups(listOf(unknown, american)).map { it.key })
        // Prateleira sem a edição brasileira, que está em outra.
        val brazilian = ChannelGrouping.brazilianKeys(listOf(unknown, tv("BR: ESPN 2", "http://br")))
        assertEquals("ESPN2@ZZ", ChannelGrouping.buildChannelGroups(listOf(unknown), brazilianKeys = brazilian).single().key)
    }

    @Test
    fun `chave do item guardado usa o pais gravado e nao repete o sufixo`() {
        assertEquals("ESPN", ChannelGrouping.cardKey("ESPN HD", "", "BR"))
        assertEquals("ESPN@US", ChannelGrouping.cardKey("ESPN HD", "", "US"))
        assertEquals("ESPN@US", ChannelGrouping.cardKey("US: ESPN HD", "", "US"))
        assertEquals("ESPN", ChannelGrouping.cardKey("ESPN HD", ""))
        // País declarado vence a regra que põe todo DAZN no Brasil.
        assertEquals("DAZN@US", ChannelGrouping.cardKey("DAZN HD", "", "US"))
        assertEquals("RADIOESPN@US", ChannelGrouping.cardKey("ESPN", "Radio · United States", "US"))
    }

    @Test
    fun `pais da entrada local vai do sinal mais forte ao mais fraco`() {
        fun country(title: String, id: String = "", declared: String = "", group: String = "") =
            ChannelGrouping.entryCountry(title, mapOf("tvg-id" to id, "tvg-country" to declared), group)
        assertEquals("US", country("US: ESPN", id = "ESPN.br"))
        assertEquals("US", country("DAZN", declared = "US"))
        assertEquals("BR", country("DAZN"))
        assertEquals("FR", country("Canal", declared = "fr"))
        assertEquals("US", country("ESPN", id = "ESPN.us@East"))
        assertEquals("BR", country("ESPN", id = "ESPN.us@Brazil", group = "country/us/official"))
        assertEquals("BR", country("Canal", id = "Canal.br@SaoPaulo"))
        // Edição regional de rede americana não é a dos EUA, nem em lista dos EUA.
        assertEquals("", country("ESPN", id = "ESPN.us@Andina", group = "country/us/official"))
        assertEquals("", country("ESPN", id = "ESPN.us", group = "country/br/community"))
        assertEquals("", country("ESPN", group = "country/br/community"))
        assertEquals("US", country("ESPN", group = "country/us/fast"))
        assertEquals("GB", country("Canal", group = "country/uk/official"))
        assertEquals("", country("Canal", id = "canal.tv"))
        assertEquals("", country("Canal"))
    }
}
