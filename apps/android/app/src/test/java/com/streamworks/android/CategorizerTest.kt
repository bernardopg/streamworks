package com.streamworks.android

import com.streamworks.android.catalog.Categorizer
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.Profile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CategorizerTest {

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
        val channels = listOf(
            ch("1", "ESPN", source = "src-a"),
            ch("2", "ESPN", source = "src-b"),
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
            ch("1", "ESPN Futebol"),
            ch("2", "ESPN Filmes"),
        )
        val profiles = listOf(
            Profile(slug = "brasil-esportes", include = listOf("espn"), exclude = listOf("filmes")),
        )
        val result = Categorizer.build(channels, profiles)
        val groups = result.groupsByCategory["esportes"] ?: emptyList()
        // "ESPN Filmes" excluído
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
}
