package com.streamworks.android.addons

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class LocalListStoreTest {
    private val m3u = """
        #EXTM3U url-tvg="http://guia.exemplo.invalid/epg.xml"
        #EXTINF:-1 tvg-id="um.br" tvg-logo="https://img.exemplo.invalid/um.png" group-title="Notícias",Canal Um HD
        #EXTVLCOPT:http-user-agent=Player/1
        http://live.exemplo.invalid/um/index.m3u8
        #EXTINF:-1 group-title="Esportes",Canal Dois, o retorno
        http://live.exemplo.invalid/dois.ts|Referer=https://live.exemplo.invalid/
        #EXTINF:-1 tvg-logo="http://img.exemplo.invalid/sem-https.png" group-title="Adultos XXX",Canal Reservado
        http://live.exemplo.invalid/reservado.ts
        #EXTINF:-1 group-title="Filmes",Filme Um (2024)
        https://vod.exemplo.invalid/movie/u/p/1.mp4
        #EXTINF:-1 group-title="Séries",Minha Série S01 E01
        http://vod.exemplo.invalid/series/u/p/11.mp4
        #EXTINF:-1 group-title="Séries",Minha Série S01 E01
        http://vod.exemplo.invalid/series/u/p/11-copia.mp4
        #EXTINF:-1 group-title="Séries",Minha Série S01E02
        http://vod.exemplo.invalid/series/u/p/12.mp4
        #EXTINF:-1,Sem endereço
        #EXTINF:-1,Endereço estranho
        rtmp://live.exemplo.invalid/x
    """.trimIndent()

    private fun store(clock: Long = 1_000): Pair<LocalListStore, File> {
        val root = Files.createTempDirectory("listas").toFile()
        return LocalListStore(root) { clock } to root
    }

    @Test
    fun readsKindsGroupsAndHeadersLikeTheServer() {
        val (lists, _) = store()
        val info = lists.store("0123456789", m3u.byteInputStream())
        assertEquals(3, info.live)
        assertEquals(1, info.movies)
        assertEquals(1, info.series)
        assertEquals(1_000L, info.refreshedAt)
        // Grupo adulto não aparece entre os gêneros nem nas fileiras.
        assertEquals(listOf("Esportes", "Notícias"), info.groups["tv"])
        val channels = lists.page("0123456789", "tv")
        assertEquals(listOf("Canal Um HD", "Canal Dois, o retorno"), channels.map { it.name })
        assertEquals("https://img.exemplo.invalid/um.png", channels[0].logo)
        assertEquals("Player/1", channels[0].headers["User-Agent"])
        assertEquals("http://live.exemplo.invalid/dois.ts", channels[1].url)
        assertEquals("https://live.exemplo.invalid/", channels[1].headers["Referer"])
        // Adulto só quando o pedido nomeia o grupo… e nem assim.
        assertTrue(lists.page("0123456789", "tv", genre = "Adultos XXX").isEmpty())
        assertEquals(listOf("Canal Dois, o retorno"), lists.page("0123456789", "tv", genre = "Esportes").map { it.name })
        assertEquals(listOf("Canal Um HD"), lists.page("0123456789", "tv", search = "  canal   UM ").map { it.name })
        assertEquals(listOf("Canal Dois, o retorno"), lists.page("0123456789", "tv", skip = 1, size = 5).map { it.name })
    }

    private val shelves = """
        #EXTM3U
        #EXTINF:-1 group-title="Canais | Animes",Canal de Anime
        http://live.exemplo.invalid/anime.ts
        #EXTINF:-1 group-title="Animes Dublados",Filme Animado
        http://vod.exemplo.invalid/movie/u/p/1.mp4
        #EXTINF:-1 group-title="Series | Crunchyroll",Robôs S01E01
        http://vod.exemplo.invalid/series/u/p/1.mp4
        #EXTINF:-1 group-title="Series | Crunchyroll",Robôs S01E02
        http://vod.exemplo.invalid/series/u/p/2.mp4
        #EXTINF:-1 group-title="Animes XXX",Reservado
        http://vod.exemplo.invalid/movie/u/p/2.mp4
        #EXTINF:-1 group-title="Filmes | Drama",A Novela
        http://vod.exemplo.invalid/movie/u/p/3.mp4
        #EXTINF:-1 group-title="Dramas Curtos",Amor em Pé
        http://vod.exemplo.invalid/movie/u/p/4.mp4
    """.trimIndent()

    @Test
    fun sectionsJoinSeriesAndMoviesOfTheirGroups() {
        val (lists, root) = store()
        val info = lists.store("0123456789", shelves.byteInputStream())
        // Título chamado "A Novela" não cria seção; canal e grupo adulto também não.
        assertEquals(listOf("anime", "novelinha"), info.sectionIds)
        assertEquals(listOf("Robôs", "Filme Animado"), lists.sectionPage("0123456789", "anime").map { it.series.ifEmpty { it.name } })
        assertEquals(listOf("Filme Animado"), lists.sectionPage("0123456789", "anime", search = "animado").map { it.name })
        assertEquals(1, lists.sectionPage("0123456789", "anime", size = 1).size)
        assertTrue(lists.sectionPage("0123456789", "dorama").isEmpty())
        // Lista gravada antes das seções: saem dos grupos guardados.
        val stored = File(root, "0123456789/info.json")
        stored.writeText(stored.readText().replace(Regex(",\"sections\":\\[[^]]*]"), ""))
        assertNull(lists.info("0123456789")?.sections)
        assertEquals(listOf("anime", "novelinha"), lists.info("0123456789")?.sectionIds)
    }

    @Test
    fun episodesGroupBySeriesAndCopiesBecomeSources() {
        val (lists, _) = store()
        lists.store("0123456789", m3u.byteInputStream())
        val series = lists.page("0123456789", "episode")
        assertEquals(listOf("Minha Série"), series.map { it.series })
        val episodes = lists.episodes("0123456789", series[0].seriesId)
        assertEquals(listOf(1 to 1, 1 to 1, 1 to 2), episodes.map { it.season to it.episode })
        assertEquals(2, lists.copies("0123456789", episodes[0].id).size)
        assertTrue(lists.copies("0123456789", "0000000000000000").isEmpty())
        assertNull(lists.item("0123456789", "movie", "0000000000000000"))
        assertEquals("Filme Um (2024)", lists.item("0123456789", "movie", lists.page("0123456789", "movie")[0].id)?.name)
    }

    @Test
    fun aBadReloadKeepsThePreviousContentAndForgetRemovesIt() {
        val (lists, root) = store()
        lists.store("0123456789", m3u.byteInputStream())
        try {
            lists.store("0123456789", "#EXTM3U\n# nada\n".byteInputStream())
            fail("lista vazia deveria falhar")
        } catch (error: AddonContractException) {
            assertTrue(error.message!!.contains("canais"))
        }
        assertEquals(3, lists.info("0123456789")?.live)
        assertTrue(File(root, "0123456789.tmp").let { !it.exists() })
        lists.forget("0123456789")
        assertNull(lists.info("0123456789"))
        assertTrue(lists.page("0123456789", "tv").isEmpty())
        try {
            lists.info("../fora")
            lists.page("../fora", "tv")
            fail("chave fora do formato")
        } catch (_: IllegalArgumentException) {
        }
    }

    @Test
    fun aHugeLineIsCutAndTheCountStopsAtTheLimit() {
        val (lists, _) = store()
        val giant = "#EXTINF:-1," + "x".repeat(200_000) + "\nhttp://live.exemplo.invalid/a.ts\n#EXTINF:-1,Normal\nhttp://live.exemplo.invalid/b.ts"
        val info = lists.store("0123456789", giant.byteInputStream())
        // O nome gigante foi cortado (linha e nome têm teto); o canal normal entra.
        assertEquals(2, info.live)
        assertTrue(lists.page("0123456789", "tv").all { it.name.length <= 200 })
        assertEquals("canal um", foldText("  Cânal   UM "))
        assertTrue(LocalListStore.looksAdult("Filmes XXX"))
        assertTrue(!LocalListStore.looksAdult("Notícias"))
    }
}
