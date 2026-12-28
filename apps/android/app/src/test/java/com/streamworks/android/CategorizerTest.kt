package com.streamworks.android

import com.streamworks.android.catalog.Categorizer
import com.streamworks.android.catalog.Category
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.Profile
import java.io.File
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

internal fun catalogFixture(section: String) =
    generateSequence(File("").absoluteFile) { it.parentFile }
        .map { File(it, "tests/fixtures/catalog_parity.json") }
        .first { it.isFile }
        .let { Json.parseToJsonElement(it.readText()).jsonObject.getValue(section) }

class CategorizerTest {
    @Serializable
    private data class Case(
        val name: String,
        val channels: List<Channel>,
        val profiles: List<Profile>,
        val categories: List<Category>,
        val cards: Map<String, Map<String, List<String>>>,
    )

    @Test
    fun `categorias e variantes seguem o ChannelStore`() {
        val cases = Json.decodeFromString<List<Case>>(catalogFixture("catalogs").toString())
        for (case in cases) {
            val result = Categorizer.build(case.channels, case.profiles)
            assertEquals(case.name, case.categories, result.categories)
            val cards = result.groupsByCategory.filterValues { it.isNotEmpty() }.mapValues { (_, groups) ->
                groups.associate { group -> group.key to group.variants.map { it.id } }
            }
            assertEquals(case.name, case.cards, cards)
        }
    }


    private fun ch(
        id: String, title: String, source: String = "src",
        group: String = "", logo: String = "",
    ) = Channel(id = id, title = title, url = "http://x/$id", logo = logo, group = group, source = source)

    @Test
    fun `build com perfil esportes inclui canal correspondente`() {
        val channels = listOf(
            ch("1", "ESPN HD", logo = "http://logo"),
            ch("2", "Globo"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("espn")),
        )
        val result = Categorizer.build(channels, profiles)
        assertTrue(result.categories.any { it.slug == "esportes" })
        assertNotNull(result.groupsByCategory["esportes"])
    }

    @Test
    fun `america latina e canais oficiais nao repetem canais`() {
        // Os perfis embarcados de verdade: as fontes brasileiras alimentavam as duas.
        val profiles = generateSequence(File("").absoluteFile) { it.parentFile }
            .map { File(it, "apps/android/app/src/main/assets/profiles.json") }
            .first { it.isFile }
            .let { Json { ignoreUnknownKeys = true }.decodeFromString<List<Profile>>(it.readText()) }
        val channels = profiles.flatMap { it.sources }.distinct().flatMap { source ->
            // "Globo" satisfaz o include de brasil-abertos.
            (0..2).map { ch("$source#$it", "Globo $source canal ${it}x", source = source) }
        }
        val result = Categorizer.build(channels, profiles)
        fun sources(shelf: String) = result.groupsByCategory.getValue(shelf)
            .flatMap { it.variants }.map { it.id.substringBefore("#") }.toSet()

        val official = sources("oficiais")
        val latam = sources("latam")
        assertTrue(official.containsAll(setOf("iptv-org-br", "br-pluto", "br-samsung", "br-m3u-cl")))
        assertTrue(latam.containsAll(setOf("iptv-org-ar", "iptv-org-mx", "iptv-org-co", "iptv-org-uy")))
        assertEquals(emptySet<String>(), official intersect latam)
    }

    private fun shelfKeys(result: Categorizer.CatalogResult, shelf: String) =
        result.groupsByCategory[shelf].orEmpty().map { it.key }.toSet()

    @Test
    fun `familia entra na prateleira mesmo com o teto cheio`() {
        val channels = listOf(
            ch("1", "Cornhole Sports", group = "Sports"),
            ch("2", "PREMIERE 4 FHD", group = "Esportes"),
            ch("3", "SporTV 2 HD", group = "Esportes"),
        )
        val profiles = listOf(Profile(slug = "brasil-esportes", include = listOf("sport"), max_entries = 1))
        val keys = shelfKeys(Categorizer.build(channels, profiles), "esportes")
        assertTrue(keys.containsAll(setOf("PREMIERE4", "SPORTV2")))
    }

    @Test
    fun `homonimos e radios ficam fora de esportes`() {
        val channels = listOf(
            ch("1", "Golden Premiere HD", group = "Filmes"),
            ch("2", "Universal Premiere HD", group = "Filmes"),
            ch("3", "ESPN 690 Jacksonville", group = "Radio · United States"),
            ch("4", "PREMIERE 2 FHD", group = "Esportes"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("esporte", "premiere", "espn")),
        )
        assertEquals(setOf("PREMIERE2"), shelfKeys(Categorizer.build(channels, profiles), "esportes"))
    }

    @Test
    fun `conteudo adulto fica fora das prateleiras`() {
        val channels = listOf(
            ch("1", "Filme Esportivo", group = "国产自拍"),
            ch("2", "Canal Esporte", group = "Esportes"),
        )
        val profiles = listOf(Profile(slug = "brasil-esportes", include = listOf("esporte")))
        val keys = shelfKeys(Categorizer.build(channels, profiles), "esportes")
        assertEquals(setOf("CANALESPORTE"), keys)
    }

    @Test
    fun `familia sai de prateleira tematica errada`() {
        val channels = listOf(
            ch("1", "Premiere 3 HD", source = "cine", group = "Filmes"),
            ch("2", "Telecine Action", source = "cine", group = "Filmes"),
        )
        val profiles = listOf(Profile(slug = "brasil-filmes-series", sources = listOf("cine")))
        val result = Categorizer.build(channels, profiles)
        assertEquals(setOf("TELECINEACTION"), shelfKeys(result, "filmes-series"))
        assertEquals(setOf("PREMIERE3"), shelfKeys(result, "esportes"))
    }

    @Test
    fun `build cria catch-all todos para canais naoPerfilados`() {
        val channels = listOf(ch("1", "Canal Desconhecido"))
        val profiles = listOf(Profile(slug = "brasil-esportes", include = listOf("futebol")))
        val result = Categorizer.build(channels, profiles)
        assertTrue(result.categories.any { it.slug == "todos" })
    }

    @Test
    fun `build cria destaque com canais com logo`() {
        val channels = listOf(
            ch("1", "ESPN HD", logo = "http://l1"),
            ch("2", "Globo HD", logo = "http://l2"),
            ch("3", "SBT HD", logo = "http://l3"),
            ch("4", "Record HD", logo = "http://l4"),
            ch("5", "Band HD", logo = "http://l5"),
            ch("6", "RedeTV HD", logo = "http://l6"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("espn")),
            Profile(slug = "brasil-oficiais", include = listOf("globo", "sbt", "record", "band", "redetv")),
        )
        val result = Categorizer.build(channels, profiles)
        assertTrue(result.categories.any { it.slug == "destaque" })
    }

    @Test
    fun `build ordena categorias por PREFERRED_ORDER`() {
        val channels = listOf(ch("1", "ESPN"))
        val profiles = listOf(
            Profile(slug = "brasil-todos"),
            Profile(slug = "brasil-esportes", include = listOf("espn")),
        )
        val result = Categorizer.build(channels, profiles)
        val slugs = result.categories.map { it.slug }
        val esportesIdx = slugs.indexOf("esportes")
        val todosIdx = slugs.indexOf("todos")
        assertTrue(esportesIdx >= 0)
        assertTrue(esportesIdx < todosIdx)
    }

    @Test
    fun `build perfil com slug desconhecido é ignorado`() {
        val channels = listOf(ch("1", "Canal"))
        val profiles = listOf(Profile(slug = "slug-inexistente"))
        val result = Categorizer.build(channels, profiles)
        assertFalse(result.categories.any { it.slug == "slug-inexistente" })
    }

    @Test
    fun `build respeita max_entries do perfil`() {
        val channels = (1..10).map { ch("$it", "ESPN $it") }
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("espn"), max_entries = 3),
        )
        val result = Categorizer.build(channels, profiles)
        val esportesGroups = result.groupsByCategory["esportes"] ?: emptyList()
        // O teto barra MARCA NOVA, não parte uma família já exibida: ESPN 1..3
        // entram pelo profile e a repescagem temática completa 4..10, porque a
        // marca ESPN já está na prateleira. Mesmo veredito do backend — sem
        // isso, o orçamento era gasto por variantes de um canal só e a família
        // aparecia cortada ao meio.
        assertEquals(10, esportesGroups.sumOf { it.variant_count })
    }

    @Test
    fun `build repesca canal de fonte fora do allowlist do profile`() {
        // Era o bug do SporTV: a prateleira mostrava UM canal enquanto a busca
        // global achava a família inteira, porque as fontes descobertas depois
        // não estavam listadas em profiles.json.
        val channels = listOf(
            ch("1", "SporTV 3 HD", source = "curada"),
            ch("2", "SporTV HD", source = "descoberta"),
            ch("3", "SporTV 2 HD", source = "descoberta"),
            ch("4", "Premiere 2 FHD", source = "descoberta"),
            ch("5", "Filme Bom", source = "descoberta"),
        )
        val profiles = listOf(
            Profile(
                slug = "brasil-esportes",
                sources = listOf("curada"),
                include = listOf("sportv", "premiere"),
                max_entries = 500,
            ),
        )
        val result = Categorizer.build(channels, profiles)
        val titles = (result.groupsByCategory["esportes"] ?: emptyList())
            .flatMap { g -> g.variants.map { it.title } }
            .toSet()
        assertEquals(
            setOf("SporTV 3 HD", "SporTV HD", "SporTV 2 HD", "Premiere 2 FHD"),
            titles,
        )
    }

    @Test
    fun `build filtragem por source`() {
        // Fora do registro de famílias: família entra na prateleira por qualquer fonte.
        val channels = listOf(
            ch("1", "Canal Rural", source = "src-a"),
            ch("2", "Canal Rural", source = "src-b"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", sources = listOf("src-a")),
        )
        val result = Categorizer.build(channels, profiles)
        val groups = result.groupsByCategory["esportes"] ?: emptyList()
        assertEquals(1, groups.sumOf { it.variant_count })
    }

    @Test
    fun `build exclude remove canais do perfil`() {
        val channels = listOf(
            ch("1", "Canal Futebol"),
            ch("2", "Canal Futebol Filmes"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("futebol"), exclude = listOf("filmes")),
        )
        val result = Categorizer.build(channels, profiles)
        val groups = result.groupsByCategory["esportes"] ?: emptyList()
        // "Canal Futebol Filmes" excluído
        assertEquals(1, groups.sumOf { it.variant_count })
    }

    @Test
    fun `build canal matched por perfil nao vai para todos`() {
        val channels = listOf(ch("1", "ESPN"))
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("espn"), max_entries = 0),
        )
        val result = Categorizer.build(channels, profiles)
        // max_entries=0 mas matchedByProfiles impede que vá para todos
        assertFalse(result.categories.any { it.slug == "todos" })
    }

    @Test
    fun `build brands extraidas dos grupos`() {
        val channels = listOf(
            ch("1", "ESPN HD", logo = "l"),
            ch("2", "ESPN FHD", logo = "l"),
            ch("3", "Globo HD", logo = "l"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("espn", "globo")),
        )
        val result = Categorizer.build(channels, profiles)
        val brands = result.brandsByCategory["esportes"] ?: emptyList()
        assertTrue(brands.isNotEmpty())
    }

    @Test
    fun `paises do mesmo canal tem cards separados com a mesma chave em toda prateleira`() {
        val channels = listOf("BR", "US", "").mapIndexed { i, country ->
            Channel(id = "e$i", title = "ESPN HD", url = "http://e$i", logo = "http://l", group = "Esportes", country = country)
        }
        val built = Categorizer.build(channels, listOf(Profile(slug = "brasil-esportes", include = listOf("espn"))))
        assertEquals(setOf("ESPN", "ESPN@US", "ESPN@ZZ"), built.groupsByCategory.getValue("esportes").map { it.key }.toSet())
        for ((slug, groups) in built.groupsByCategory) for (card in groups) {
            assertEquals("$slug ${card.key}", 1, card.variants.map { it.country }.distinct().size)
        }
    }
}
