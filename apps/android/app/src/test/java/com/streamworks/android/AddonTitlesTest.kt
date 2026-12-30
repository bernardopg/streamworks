package com.streamworks.android

import com.streamworks.android.data.AddonCatalogRow
import com.streamworks.android.data.AddonItem
import com.streamworks.android.data.AddonMeta
import com.streamworks.android.data.AddonStream
import com.streamworks.android.data.AddonSubtitle
import com.streamworks.android.data.AddonSubtitleStore
import com.streamworks.android.data.registerSubtitles
import com.streamworks.android.data.AddonVideo
import com.streamworks.android.data.AddonListInfo
import com.streamworks.android.data.AddonLink
import com.streamworks.android.data.AddonNeedsConfiguration
import com.streamworks.android.data.InstalledAddon
import com.streamworks.android.data.looksLikeListUrl
import com.streamworks.android.data.summary
import com.streamworks.android.data.looksLikeAddonUrl
import com.streamworks.android.ui.addonHealthLabel
import com.streamworks.android.ui.addonSummary
import com.streamworks.android.data.MAX_ADDON_VARIANTS
import com.streamworks.android.data.RemoteHubClient
import com.streamworks.android.data.VodTitle
import com.streamworks.android.data.addonRef
import com.streamworks.android.data.episodes
import com.streamworks.android.data.isAddonSeries
import com.streamworks.android.data.seasons
import com.streamworks.android.data.toPlaybackGroup
import com.streamworks.android.data.toVodTitle
import com.streamworks.android.data.unplayableReason
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** ADD-05: títulos e streams de addon no formato que o Cinema e o player já usam. */
class AddonTitlesTest {
    private val movie = AddonItem("sx:1", "movie", "Filme Um", "https://img.exemplo.invalid/um.jpg", "2024–", listOf("Drama", "Ação"), "Sinopse")
    private val series = AddonItem("tt9", "series", "Série Nove")

    @Test
    fun addonItemBecomesACinemaTitle() {
        val title = movie.toVodTitle()
        assertEquals("addon:movie:sx:1", title.id)
        assertEquals("Filme Um", title.title)
        assertEquals("https://img.exemplo.invalid/um.jpg", title.logo)
        assertEquals("Drama", title.genre)
        assertEquals(2024, title.year)
        assertEquals("Sinopse", title.meta?.overview)
        // O id do conteúdo pode ter ":" (episódio do IMDb): só o tipo é cortado.
        assertEquals("movie" to "sx:1", title.addonRef())
        assertFalse(title.isAddonSeries())
        assertTrue(series.toVodTitle().isAddonSeries())
        assertNull(series.toVodTitle().year)
        assertNull(VodTitle(id = "vod_1", title = "Do catálogo").addonRef())
        assertNull(VodTitle(id = "addon:movie:", title = "Sem id").addonRef())
        assertNull(VodTitle(id = "addon::x", title = "Sem tipo").addonRef())
    }

    @Test
    fun seriesMetaBecomesSeasonsAndEpisodes() {
        val meta = AddonMeta(
            "tt9", "series", "Série Nove", description = "Sobre a série", genres = listOf("Drama"),
            videos = listOf(
                AddonVideo("tt9:0:1", "Extra", 0, 1),
                AddonVideo("tt9:2:1", "", 2, 1),
                AddonVideo("tt9:1:2", "Segundo", 1, 2),
                AddonVideo("tt9:1:1", "Piloto", 1, 1),
                AddonVideo("tt9:solto", "Sem temporada"),
            ),
        )
        assertEquals(listOf(1 to 3, 2 to 1, 0 to 1), meta.seasons().map { it.season to it.episode_count })
        val parent = series.toVodTitle()
        val first = meta.episodes(parent, 1)
        assertEquals(listOf("Sem temporada", "Piloto", "Segundo"), first.map { it.title })
        assertEquals("addon:series:tt9:1:1", first[1].id)
        assertEquals(1, first[1].season)
        assertEquals(1, first[1].episode)
        // Episódio não é confundido com a série ao ser aberto.
        assertFalse(first[1].isAddonSeries())
        assertEquals("series" to "tt9:1:1", first[1].addonRef())
        val second = meta.episodes(parent, 2).single()
        assertEquals("Episódio 1", second.title)
        assertEquals("Série Nove", second.meta?.title)
        assertTrue(meta.episodes(parent, 7).isEmpty())
    }

    @Test
    fun onlyPlayableStreamsBecomeSources() {
        val title = movie.toVodTitle()
        val streams = listOf(
            AddonStream("url", "2160p", url = "https://cdn.exemplo.invalid/a.m3u8", quality = "4K", addon_name = "Addon Um", playable = true, headers = mapOf("Referer" to "https://cdn.exemplo.invalid/")),
            AddonStream("infoHash", "Torrent", playable = false, reason = "torrent precisa de um resolvedor"),
            AddonStream("url", "", url = "http://cdn.exemplo.invalid/b.mp4", quality = "", addon_name = "Addon Dois", playable = true),
            AddonStream("url", "Interno", url = "http://10.0.0.1/c.mp4", playable = false, reason = "endereço de rede interna"),
            AddonStream("url", "Esquema estranho", url = "rtmp://cdn.exemplo.invalid/d", playable = true),
        )
        val group = streams.toPlaybackGroup(title, "Filme Um")!!
        assertEquals("addon:movie:sx:1", group.key)
        assertEquals("Filme Um", group.display_name)
        assertEquals(2, group.variant_count)
        assertEquals(listOf("4K", "HD"), group.variants.map { it.quality })
        assertEquals("Addon Um · 2160p", group.primary.label)
        assertEquals("Addon Dois", group.variants[1].label)
        assertEquals("https://cdn.exemplo.invalid/", group.primary.headers["Referer"])
        assertEquals("https://img.exemplo.invalid/um.jpg", group.primary.logo)

        // ADD-18: a chave ClearKey da fonte fica à mão do player, pela URL.
        val keys = mapOf("0a".repeat(16) to "f5".repeat(16))
        val dash = AddonStream("url", "DASH", url = "https://cdn.exemplo.invalid/protegido.mpd", playable = true, clear_keys = keys)
        listOf(dash).toPlaybackGroup(title, "Filme Um")
        assertEquals(keys, com.streamworks.android.data.AddonClearKeyStore.get("https://cdn.exemplo.invalid/protegido.mpd"))
        assertTrue(com.streamworks.android.data.AddonClearKeyStore.get("https://cdn.exemplo.invalid/a.m3u8").isEmpty())

        assertNull(streams.filterNot { it.playable }.toPlaybackGroup(title, "Filme Um"))
        assertEquals("torrent precisa de um resolvedor", streams.unplayableReason())
        assertEquals("Nenhum addon tem stream para este título.", emptyList<AddonStream>().unplayableReason())
        assertEquals("Os streams deste título só abrem fora do app.", listOf(AddonStream("externalUrl")).unplayableReason())
        val many = List(30) { AddonStream("url", url = "https://cdn.exemplo.invalid/$it.mp4", playable = true) }
        assertEquals(MAX_ADDON_VARIANTS, many.toPlaybackGroup(title, "Filme Um")!!.variant_count)
    }

    @Test
    fun eachSourceGetsItsOwnSubtitlesThenTheSharedOnes() {
        AddonSubtitleStore.clear()
        val title = movie.toVodTitle()
        val pt = AddonSubtitle("https://s.exemplo.invalid/pt.srt", "por", "Português")
        val en = AddonSubtitle("https://s.exemplo.invalid/en.srt", "eng", "")
        val streams = listOf(
            AddonStream("infoHash", "Torrent", playable = false, subtitles = listOf(en)),
            AddonStream("url", "A", url = "https://cdn.exemplo.invalid/a.mp4", playable = true, subtitles = listOf(en, pt)),
            AddonStream("url", "B", url = "https://cdn.exemplo.invalid/b.mp4", playable = true),
        )
        val group = streams.toPlaybackGroup(title, "Filme Um")!!
        streams.registerSubtitles(group, listOf(pt)) { "proxy?url=$it" }

        val first = AddonSubtitleStore.forVariant(group.variants[0].id)
        // As do stream primeiro; a compartilhada repetida não entra duas vezes.
        assertEquals(listOf("proxy?url=https://s.exemplo.invalid/en.srt", "proxy?url=https://s.exemplo.invalid/pt.srt"), first.map { it.url })
        assertEquals(listOf("ENG", "Português"), first.map { it.label })
        assertEquals(listOf("por"), AddonSubtitleStore.forVariant(group.variants[1].id).map { it.lang })
        assertTrue(AddonSubtitleStore.forVariant("vod:outro").isEmpty())

        // Sem legendas, a entrada antiga da mesma fonte some.
        streams.registerSubtitles(group, emptyList()) { it }
        assertTrue(AddonSubtitleStore.forVariant(group.variants[1].id).isEmpty())
        // O registro é limitado: as fontes mais antigas saem.
        repeat(80) { AddonSubtitleStore.put("v$it", listOf(com.streamworks.android.data.ExternalSubtitle("u", "por", "Português"))) }
        assertTrue(AddonSubtitleStore.forVariant("v0").isEmpty())
        assertEquals(1, AddonSubtitleStore.forVariant("v79").size)
        AddonSubtitleStore.clear()
    }

    @Test
    fun managementWritesUseTheDeviceBearerAndSurfaceTheServerReason() = runBlocking {
        val seen = mutableListOf<Triple<String, String, String>>()
        var bearer: String? = null
        var refuse = false
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            val sent = exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            seen += Triple(exchange.requestMethod, exchange.requestURI.rawPath, sent)
            bearer = exchange.requestHeaders.getFirst("Authorization")
            val (code, body) = when {
                exchange.requestMethod == "GET" -> 200 to """{"ok":true,"can_manage":true,"limits":{"addons":32},"addons":[{"id":"org.exemplo.um","name":"Addon Um","version":"1.0.0","enabled":true,"health":"paused","catalogs":2,"resources":["catalog","stream","outro"],"p2p":true,"adult":true,"last_error_message":"o addon não respondeu a tempo"}]}"""
                refuse && exchange.requestURI.rawPath.endsWith("/remove") -> 401 to """{"ok":false,"error":"token de controle ausente ou invalido"}"""
                refuse -> 400 to """{"ok":false,"error":"manifesto com id inválido"}"""
                else -> 200 to """{"ok":true}"""
            }
            val payload = body.toByteArray()
            exchange.sendResponseHeaders(code, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/catalog") { "device-token" }
            val installed = api.addonsInstalled()
            assertTrue(installed.can_manage)
            val addon = installed.addons.single()
            assertEquals("Em pausa", addonHealthLabel(addon))
            assertEquals("Desabilitado", addonHealthLabel(addon.copy(enabled = false)))
            assertEquals("Com falhas", addonHealthLabel(addon.copy(health = "degraded")))
            assertEquals("Respondendo", addonHealthLabel(addon.copy(health = "ok")))
            assertEquals("catálogo · streams · outro · 2 fileiras · P2P · adulto", addonSummary(addon))
            assertEquals("1 fileira", addonSummary(InstalledAddon("x", catalogs = 1)))
            assertEquals("", addonSummary(InstalledAddon("x")))

            api.addonInstall(" stremio://addon.exemplo.invalid/manifest.json ")
            api.addonSetEnabled("org.exemplo.um", false)
            api.addonRemove("org.exemplo.um")
            assertEquals("Bearer device-token", bearer)
            assertEquals(
                listOf(
                    Triple("GET", "/catalog/api/addons", ""),
                    Triple("POST", "/catalog/api/addons", """{"url":"stremio://addon.exemplo.invalid/manifest.json"}"""),
                    Triple("POST", "/catalog/api/addons/update", """{"id":"org.exemplo.um","enabled":false}"""),
                    Triple("POST", "/catalog/api/addons/remove", """{"id":"org.exemplo.um"}"""),
                ),
                seen,
            )
            // A recusa do servidor chega com o motivo; credencial sem escopo, com a mensagem do app.
            refuse = true
            assertEquals("manifesto com id inválido", runCatching { api.addonInstall("https://addon.exemplo.invalid/manifest.json") }.exceptionOrNull()?.message)
            assertEquals("Servidor recusou a credencial deste aparelho (HTTP 401)", runCatching { api.addonRemove("org.exemplo.um") }.exceptionOrNull()?.message)
            // URL que não é de addon nem sai do aparelho.
            val before = seen.size
            for (bad in listOf("", "addon.exemplo.invalid", "ftp://addon.exemplo.invalid/x", "https://a b.invalid/manifest.json", "https://x")) {
                assertFalse(looksLikeAddonUrl(bad))
                assertTrue(runCatching { api.addonInstall(bad) }.isFailure)
            }
            assertTrue(runCatching { api.addonSetEnabled("a/b", true) }.isFailure)
            assertEquals(before, seen.size)
            assertTrue(looksLikeAddonUrl("http://nas.lan:7000/manifest.json"))
        } finally { server.stop(0) }
    }

    @Test
    fun streamsAskForTheAudioPreferenceAndThePreviousBingeGroup() = runBlocking {
        val queries = mutableListOf<String?>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            queries += exchange.requestURI.rawQuery
            val body = """{"ok":true,"streams":[{"kind":"url","url":"https://cdn.exemplo.invalid/a.mp4","playable":true,"binge_group":"rel-a"}]}""".toByteArray()
            exchange.sendResponseHeaders(200, body.size.toLong())
            exchange.responseBody.use { it.write(body) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/catalog") { "device-token" }
            assertEquals("rel-a", api.addonStreams("series", "sx1:1:2", audio = "dub", binge = "rel-a").single().binge_group)
            api.addonStreams("movie", "tt1", audio = "xx", binge = "b".repeat(200))
            api.addonStreams("movie", "tt1")
            assertEquals(listOf("remote=1&audio=dub&binge=rel-a", "remote=1", "remote=1"), queries)
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun addonLinksOnlyYieldTheManifestUrl() {
        val manifest = "https://addon.exemplo.invalid/cfg/manifest.json"
        val encoded = java.net.URLEncoder.encode(manifest, "UTF-8")
        assertEquals(manifest, AddonLink.urlFrom("streamworks://addon?url=$encoded"))
        assertEquals(manifest, AddonLink.urlFrom("streamworks://addon/?url=$encoded"))
        assertEquals("stremio://addon.exemplo.invalid/manifest.json", AddonLink.urlFrom("stremio://addon.exemplo.invalid/manifest.json"))
        assertNull(AddonLink.urlFrom("streamworks://play?url=$encoded"))
        assertNull(AddonLink.urlFrom("streamworks://addon/outra?url=$encoded"))
        assertNull(AddonLink.urlFrom("streamworks://addon"))
        assertNull(AddonLink.urlFrom("https://addon.exemplo.invalid/manifest.json"))
        assertNull(AddonLink.urlFrom("streamworks://addon?url=" + java.net.URLEncoder.encode("javascript:alert(1)", "UTF-8")))
        assertNull(AddonLink.urlFrom("streamworks://addon?url=" + java.net.URLEncoder.encode("https://eu:senha@addon.exemplo.invalid/manifest.json", "UTF-8")))
        assertNull(AddonLink.urlFrom("streamworks://addon?url=" + "a".repeat(5000)))
        assertNull(AddonLink.urlFrom("stremio://x"))
        assertNull(AddonLink.urlFrom(null))
        AddonLink.offer(manifest)
        assertEquals(manifest, AddonLink.flow.value)
        assertEquals(manifest, AddonLink.take())
        assertNull(AddonLink.take())
    }

    @Test
    fun addonThatNeedsConfigurationBringsItsPage() = runBlocking {
        val seen = mutableListOf<String>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            val sent = exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            seen += exchange.requestURI.rawPath
            val body = when {
                exchange.requestURI.rawPath.endsWith("/configure") -> """{"ok":true,"configure_url":"https://addon.exemplo.invalid/cfg/configure"}"""
                "precisa" in sent -> """{"ok":false,"error":"este addon precisa ser configurado","configure_url":"https://addon.exemplo.invalid/configure"}"""
                "estranho" in sent -> """{"ok":false,"configure_url":"javascript:alert(1)"}"""
                else -> """{"ok":true}"""
            }.toByteArray()
            exchange.sendResponseHeaders(200, body.size.toLong())
            exchange.responseBody.use { it.write(body) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/catalog") { "device-token" }
            val needs = runCatching { api.addonInstall("https://addon.exemplo.invalid/precisa/manifest.json") }.exceptionOrNull()
            assertTrue(needs is AddonNeedsConfiguration)
            assertEquals("https://addon.exemplo.invalid/configure", (needs as AddonNeedsConfiguration).configureUrl)
            assertEquals("este addon precisa ser configurado", needs.message)
            // Página fora de http(s) não vira botão: é recusa comum.
            val odd = runCatching { api.addonInstall("https://addon.exemplo.invalid/estranho/manifest.json") }.exceptionOrNull()
            assertFalse(odd is AddonNeedsConfiguration)
            api.addonInstall("https://addon.exemplo.invalid/cfg/manifest.json")
            assertEquals("https://addon.exemplo.invalid/cfg/configure", api.addonConfigure("org.exemplo.um"))
            assertEquals("/catalog/api/addons/configure", seen.last())
            assertTrue(InstalledAddon("x").configurable.not())
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun userListsAreCreatedThroughTheServerAndSummarised() = runBlocking {
        val seen = mutableListOf<Pair<String, String>>()
        var refuse = false
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            val sent = exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            seen += exchange.requestURI.rawPath to sent
            val (code, body) = when {
                exchange.requestMethod == "GET" -> 200 to """{"ok":true,"can_manage":true,"addons":[{"id":"lista.0123456789","name":"Minha lista","version":"1.0.0"}],"lists":{"lista.0123456789":{"kind":"m3u","live":1200,"movies":1,"series":0,"refreshed_at":1800000000,"error":"a lista demorou demais para baixar"}}}"""
                refuse -> 400 to """{"ok":false,"error":"endereço da lista bloqueado (rede privada)"}"""
                else -> 200 to """{"ok":true}"""
            }
            val payload = body.toByteArray()
            exchange.sendResponseHeaders(code, payload.size.toLong())
            exchange.responseBody.use { it.write(payload) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/catalog") { "device-token" }
            val info = api.addonsInstalled().lists.getValue("lista.0123456789")
            assertEquals("Lista M3U · 1.200 canais · 1 filme", info.summary())
            assertEquals("a lista demorou demais para baixar", info.error)
            assertEquals("Conta Xtream · 1 canal · 2 filmes · 3 séries", AddonListInfo("xtream", 1, 2, 3).summary())
            assertEquals("Lista M3U", AddonListInfo().summary())
            assertEquals("Lista do Saimo · 2 canais", AddonListInfo("saimo", 2, 0, 0).summary())
            assertEquals("Canais FAST · 189 canais", AddonListInfo("fast", 189, 0, 0).summary())

            // Servidor anterior à ADD-09 não manda `lists`.
            assertTrue(com.streamworks.android.data.AddonsInstalled().lists.isEmpty())

            api.addonListCreate(" Minha lista ", " http://painel.exemplo.invalid/lista.m3u ")
            api.addonAccountCreate("Conta", "http://painel.exemplo.invalid:8080", " u ", " com espaço ")
            assertEquals(
                listOf(
                    "/catalog/api/addons/lists" to """{"kind":"m3u","name":"Minha lista","url":"http://painel.exemplo.invalid/lista.m3u"}""",
                    "/catalog/api/addons/lists" to """{"kind":"xtream","name":"Conta","server":"http://painel.exemplo.invalid:8080","username":"u","password":" com espaço "}""",
                ),
                seen.drop(1),
            )
            refuse = true
            assertEquals(
                "endereço da lista bloqueado (rede privada)",
                runCatching { api.addonListCreate("x", "http://10.0.0.9/l.m3u") }.exceptionOrNull()?.message,
            )
            // O que não é lista nem conta não sai do aparelho.
            val before = seen.size
            assertTrue(runCatching { api.addonListCreate("", "http://painel.exemplo.invalid/l.m3u") }.isFailure)
            assertTrue(runCatching { api.addonListCreate("x", "painel.exemplo.invalid") }.isFailure)
            assertTrue(runCatching { api.addonAccountCreate("", "http://painel.exemplo.invalid", "u", "p") }.isFailure)
            assertTrue(runCatching { api.addonAccountCreate("x", "painel", "u", "p") }.isFailure)
            assertTrue(runCatching { api.addonAccountCreate("x", "http://painel.exemplo.invalid", " ", "p") }.isFailure)
            assertTrue(runCatching { api.addonAccountCreate("x", "http://painel.exemplo.invalid", "u", "") }.isFailure)
            assertEquals(before, seen.size)
            for (bad in listOf("", "ftp://x.exemplo.invalid/l", "http://a b.invalid/l.m3u", "http://x")) assertFalse(looksLikeListUrl(bad))
            assertTrue(looksLikeListUrl("https://painel.exemplo.invalid/get.php?username=u&password=p"))
        } finally { server.stop(0) }
    }

    @Test
    fun clientReadsAddonRoutesThroughTheGateway() = runBlocking {
        val paths = mutableListOf<String>()
        var bearer: String? = null
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            paths += exchange.requestURI.rawPath + (exchange.requestURI.rawQuery?.let { "?$it" } ?: "")
            bearer = exchange.requestHeaders.getFirst("Authorization")
            val path = exchange.requestURI.rawPath
            val body = when {
                path.endsWith("/api/addons/catalogs") -> """{"ok":true,"catalogs":[{"addon":"org.exemplo.um","addon_name":"Addon Um","type":"movie","id":"destaques","name":"Destaques","search":true,"search_only":false,"genres":[]}]}"""
                "/api/addons/catalog/" in path -> """{"ok":true,"items":[{"id":"sx:1","type":"movie","name":"Filme Um","poster":"","genres":["Drama"],"source":"own","campo_novo":1}],"has_more":false}"""
                path.endsWith("/api/addons/search") -> """{"ok":true,"query":"um","rows":[{"addon":"a","items":[{"id":"sx:1","type":"movie","name":"Filme Um","source":"none"}]}]}"""
                "/api/addons/subtitles/" in path -> """{"ok":true,"subtitles":[{"id":"1","url":"https://s.exemplo.invalid/pt.srt","lang":"por","label":"Português","track":"/api/addons/subtitle?url=x"}],"addons":[]}"""
                "/api/addons/meta/" in path && path.endsWith("nada") -> """{"ok":false,"meta":null,"addons":[]}"""
                "/api/addons/meta/" in path -> """{"ok":true,"meta":{"id":"tt9","type":"series","name":"Série","videos":[{"id":"tt9:1:1","title":"Piloto","season":1,"episode":1}]}}"""
                path.endsWith("/p2p1") -> """{"ok":true,"streams":[{"kind":"infoHash","url":"/api/addons/torrent/bilhete.1.9.ab/Um%20Filme.mp4","playable":true,"subtitles":[]}],"addons":[]}"""
                else -> """{"ok":true,"streams":[{"kind":"url","url":"https://cdn.exemplo.invalid/a.m3u8","playable":true,"quality":"FHD","subtitles":[]}],"addons":[]}"""
            }.toByteArray()
            exchange.sendResponseHeaders(200, body.size.toLong())
            exchange.responseBody.use { it.write(body) }
        }
        server.start()
        try {
            val api = RemoteHubClient("http://127.0.0.1:${server.address.port}/catalog") { "device-token" }
            // ADD-08: o torrent do motor do servidor vira URL do próprio servidor, no prefixo do gateway.
            assertEquals(
                "http://127.0.0.1:${server.address.port}/catalog/api/addons/torrent/bilhete.1.9.ab/Um%20Filme.mp4",
                api.addonStreams("movie", "p2p1").single().url,
            )
            val row = api.addonCatalogs().catalogs.single()
            assertEquals("Addon Um", row.addon_name)
            val film = api.addonCatalog(row).items.single()
            assertEquals("Filme Um", film.name)
            assertEquals("own", film.toVodTitle().source)
            assertEquals("none", api.addonSearch(" um ").rows.single().items.single().toVodTitle().source)
            assertEquals("Piloto", api.addonMeta("series", "tt9")!!.videos.single().title)
            assertNull(api.addonMeta("series", "nada"))
            assertTrue(api.addonStreams("series", "tt9:1:1").single().playable)
            assertEquals("Português", api.addonSubtitles("series", "tt9:1:1").single().label)
            // O player busca a legenda pelo proxy do servidor, dentro do prefixo do gateway.
            assertEquals(
                "http://127.0.0.1:${server.address.port}/catalog/api/addons/subtitle?url=https%3A%2F%2Fs.exemplo.invalid%2Fa%20b.srt",
                api.subtitleProxyUrl("https://s.exemplo.invalid/a b.srt"),
            )
            assertEquals("Bearer device-token", bearer)
            assertEquals(
                listOf(
                    "/catalog/api/addons/streams/movie/p2p1?remote=1",
                    "/catalog/api/addons/catalogs",
                    "/catalog/api/addons/catalog/org.exemplo.um/movie/destaques?remote=1",
                    "/catalog/api/addons/search?q=um&remote=1",
                    "/catalog/api/addons/meta/series/tt9?remote=1",
                    "/catalog/api/addons/meta/series/nada?remote=1",
                    "/catalog/api/addons/streams/series/tt9:1:1?remote=1",
                    "/catalog/api/addons/subtitles/series/tt9:1:1",
                ),
                paths,
            )
            // Nada que mude o caminho do pedido sai do aparelho.
            for (bad in listOf("", "a/b", "x\n", "y".repeat(300))) {
                assertTrue(runCatching { api.addonStreams("movie", bad) }.isFailure)
                assertTrue(runCatching { api.addonMeta(bad, "tt1") }.isFailure)
                assertTrue(runCatching { api.addonSubtitles("movie", bad) }.isFailure)
                assertTrue(runCatching { api.addonCatalog(AddonCatalogRow(bad, "movie", "x")) }.isFailure)
            }
            assertTrue(runCatching { api.addonSearch("a") }.isFailure)
            assertEquals(8, paths.size)
        } finally { server.stop(0) }
    }
}
