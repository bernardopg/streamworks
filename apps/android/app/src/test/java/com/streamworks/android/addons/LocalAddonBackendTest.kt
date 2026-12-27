package com.streamworks.android.addons

import com.streamworks.android.data.AddonCatalogRow
import com.streamworks.android.data.AddonNeedsConfiguration
import com.streamworks.android.data.AddonStream
import com.streamworks.android.data.AddonSubtitle
import com.streamworks.android.data.MemoryPreferences
import java.io.File
import java.net.InetAddress
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

/** Addon e lista sintéticos num servidor local; nada de addon de terceiro. */
class LocalAddonBackendTest {
    private val server = MockWebServer()
    private var allowLocal = true
    /** O addon sintético está em 127.0.0.1: a rede do teste sempre o alcança. */
    private var netAlwaysLocal = false
    private lateinit var registry: LocalAddonRegistry
    private lateinit var root: File
    private lateinit var backend: LocalAddonBackend
    private var now = 1_000_000L

    private fun manifest(id: String = "org.exemplo.sintetico", configurationRequired: Boolean = false, adult: Boolean = false) = """
        {"id":"$id","version":"1.0.0","name":"Sintético","description":"Addon de teste",
         "types":["movie","series"],"resources":["catalog","meta","stream","subtitles"],"idPrefixes":["sx"],
         "catalogs":[{"type":"movie","id":"destaques","name":"Destaques","extra":[{"name":"search"},{"name":"skip"}]},
                     {"type":"movie","id":"so-busca","name":"Busca","extra":[{"name":"search","isRequired":true}]},
                     {"type":"movie","id":"por-genero","name":"Gênero","extra":[{"name":"genre","isRequired":true}]}],
         "behaviorHints":{"configurable":true,"configurationRequired":$configurationRequired,"adult":$adult}}
    """.trimIndent()

    private val list = """
        #EXTM3U
        #EXTINF:-1 group-title="Abertos",Canal Um
        http://live.exemplo.invalid/um.ts
        #EXTINF:-1 group-title="Filmes",Filme Dublado 1080p
        http://vod.exemplo.invalid/movie/u/p/1.mp4
        #EXTINF:-1 group-title="Séries",Série X S01E01
        http://vod.exemplo.invalid/series/u/p/11.mp4
        #EXTINF:-1 group-title="Séries",Série X S01E01 720p
        http://vod.exemplo.invalid/series/u/p/11b.mp4
    """.trimIndent()

    private fun json(body: String) = MockResponse.Builder().code(200).body(body).build()

    @Before
    fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.url.encodedPath
                val base = server.url("/").toString().trimEnd('/')
                return when {
                    path == "/addon/manifest.json" -> json(manifest())
                    path == "/estantes/manifest.json" -> json(
                        """{"id":"org.exemplo.estantes","version":"1.0.0","name":"Estantes","description":"x","types":["anime","series"],"resources":["catalog"],
                          "catalogs":[{"type":"anime","id":"alta","name":"Em alta"},{"type":"series","id":"kd","name":"K-Drama"},
                                      {"type":"series","id":"b","name":"Novelas","extra":[{"name":"search","isRequired":true}]}]}""",
                    )
                    path == "/estantes.m3u" -> json(
                        "#EXTM3U\n#EXTINF:-1 group-title=\"Animes\",Filme Animado\nhttp://vod.exemplo.invalid/movie/u/p/1.mp4\n" +
                            "#EXTINF:-1 group-title=\"Animes\",Robôs S01E01\nhttp://vod.exemplo.invalid/series/u/p/1.mp4\n",
                    )
                    path == "/cfg/manifest.json" -> json(manifest("org.exemplo.cfg", configurationRequired = true))
                    path == "/adulto/manifest.json" -> json(manifest("org.exemplo.adulto", adult = true))
                    path == "/addon/catalog/movie/destaques.json" -> json("""{"metas":[{"id":"sx:1","type":"movie","name":"Filme Um","releaseInfo":2024},{"id":"sx:1","type":"movie","name":"Repetido"}]}""")
                    path == "/addon/catalog/movie/destaques/search=um.json" -> json("""{"metas":[{"id":"sx:1","type":"movie","name":"Filme Um"}]}""")
                    path.startsWith("/addon/catalog/movie/so-busca/") -> json("""{"metas":[]}""")
                    path == "/addon/meta/series/sx:9.json" -> json("""{"meta":{"id":"sx:9","type":"series","name":"Série Nove","videos":[{"id":"sx:9:1:1","title":"Piloto","season":1,"episode":1},{"id":"sx:9:1:1"}]}}""")
                    path == "/addon/stream/movie/sx:1.json" -> json(
                        """{"streams":[
                          {"name":"Sintético","title":"Filme 720p LEG","url":"https://cdn.exemplo.invalid/a.mp4","behaviorHints":{"bingeGroup":"rel-b"}},
                          {"name":"Sintético","title":"Filme 1080p DUB","url":"https://cdn.exemplo.invalid/b.mp4","subtitles":[{"id":"1","url":"$base/legenda.srt","lang":"por"}],"behaviorHints":{"bingeGroup":"rel-a"}},
                          {"name":"Sintético","title":"Torrent 4K","infoHash":"${"a".repeat(40)}"},
                          {"name":"Sintético","title":"Rede da casa","url":"http://192.168.0.10/c.mp4"},
                          {"name":"Sintético","title":"Filme XXX","url":"https://cdn.exemplo.invalid/d.mp4"}
                        ]}""",
                    )
                    path == "/addon/subtitles/movie/sx:1.json" -> json("""{"subtitles":[{"id":"e","url":"$base/legenda-en.vtt","lang":"eng"},{"id":"p","url":"$base/legenda.srt","lang":"por"}]}""")
                    path == "/legenda.srt" -> MockResponse.Builder().code(200)
                        .body(Buffer().write("1\n00:00:01,000 --> 00:00:02,000\nAção\n".toByteArray(Charsets.ISO_8859_1))).build()
                    path == "/legenda-en.vtt" -> json("WEBVTT\n\n00:01.000 --> 00:02.000\nAction\n")
                    path == "/lista.m3u" -> json(list)
                    path == "/get.php" -> json(list)
                    path == "/vazia.m3u" -> json("#EXTM3U\n")
                    path == "/player_api.php" -> if (request.url.queryParameter("vod_id") == "1") {
                        json("""{"info":{"plot":"  Sinopse sintética.  ","movie_image":"http://img.exemplo.invalid/filme.jpg"}}""")
                    } else json("não é json")
                    path == "/so-acervo/indice.txt" -> json("base: 0 http://vod.exemplo.net/movie/u/p/\nA\t1\t0\t0\n")
                    path == "/saimo/canais.txt" -> json(
                        "canal: Canal Saimo\ncategoria: Abertos\nfonte: https://live.exemplo.net/a.m3u8\nqualidade: FHD\n" +
                            "fonte: https://live.exemplo.net/b.mpd\nchave: ${"0a".repeat(16)}:${"f5".repeat(16)}\n",
                    )
                    path == "/saimo/radios.txt" -> json("Rádio Saimo|https://radio.exemplo.net/um\n")
                    path == "/so-canais/canais.txt" -> json("canal: Sozinho\nfonte: https://live.exemplo.net/c.m3u8\n")
                    path == "/volta" -> MockResponse.Builder().code(302).addHeader("Location", "http://10.0.0.1/x").build()
                    path == "/grande" -> json("x".repeat(300_000))
                    else -> MockResponse.Builder().code(404).build()
                }
            }
        }
        server.start()
        root = Files.createTempDirectory("addons").toFile()
        registry = LocalAddonRegistry(MemoryPreferences())
        backend = LocalAddonBackend(
            registry = registry,
            lists = LocalListStore(File(root, "listas")) { now },
            net = AddonNet({ allowLocal || netAlwaysLocal }),
            allowLocal = { allowLocal },
            subtitleDir = File(root, "legendas"),
            scope = CoroutineScope(SupervisorJob() + Dispatchers.IO),
            clock = { now },
        )
    }

    @After
    fun stop() {
        server.close()
        root.deleteRecursively()
    }

    private fun url(path: String) = server.url(path).toString()

    @Test
    fun installsBrowsesAndSortsStreamsLikeTheServer() = runBlocking {
        backend.addonInstall(url("/addon/manifest.json"))
        val installed = backend.addonsInstalled()
        assertTrue(installed.can_manage)
        assertEquals("Sintético", installed.addons.single().name)
        assertTrue(installed.addons.single().configurable)
        // A URL do addon não chega à tela.
        assertFalse(installed.toString().contains(server.hostName + ":" + server.port))

        val rows = backend.addonCatalogs().catalogs
        assertEquals(listOf("destaques" to false, "so-busca" to true), rows.map { it.id to it.search_only })
        val page = backend.addonCatalog(rows[0])
        assertEquals(listOf("Filme Um"), page.items.map { it.name })
        assertEquals("2024", page.items[0].release_info)
        assertEquals(listOf("Filme Um"), backend.addonSearch("um").rows.flatMap { r -> r.items.map { it.name } })

        val meta = backend.addonMeta("series", "sx:9")!!
        assertEquals(listOf("Piloto"), meta.videos.map { it.title })
        assertNull(backend.addonMeta("movie", "tt1"))

        val streams = backend.addonStreams("movie", "sx:1", audio = "dub", binge = "rel-b")
        // Adulto some; torrent e rede da casa ficam, sem tocar, no fim.
        assertEquals(listOf("Filme 720p LEG", "Filme 1080p DUB", "Rede da casa", "Torrent 4K"), streams.map { it.title })
        allowLocal = false
        netAlwaysLocal = true
        val blocked = backend.addonStreams("movie", "sx:1", audio = "dub", binge = "")
        assertEquals(listOf("Filme 1080p DUB", "Filme 720p LEG", "Torrent 4K", "Rede da casa"), blocked.map { it.title })
        assertEquals(LocalAddonBackend.PRIVATE_REASON, blocked.last().reason)
        assertEquals(LocalAddonBackend.TORRENT_REASON, blocked[2].reason)
        assertEquals("Português", blocked[0].subtitles.single().label)
    }

    @Test
    fun availabilityUsesActiveStreamManifestsWithoutProbingTitles() = runBlocking {
        val catalog = LocalAddon("catalog", url("/addon"), manifest().replace("\"stream\",", ""))
        registry.put(catalog)
        val row = backend.addonCatalogs().catalogs.first()
        assertEquals("none", backend.addonCatalog(row).items.single().source)
        assertEquals("none", backend.addonSearch("um").rows.single().items.single().source)
        assertEquals(3, server.requestCount) // Fileira e duas buscas, nenhum stream.
        val provider = LocalAddon("provider", url("/provider"), manifest("org.exemplo.provider"))
        registry.put(provider)
        assertEquals(null, backend.addonCatalog(row).items.single().source)
        backend.addonSetEnabled(provider.key, false)
        assertEquals("none", backend.addonCatalog(row).items.single().source)
        assertEquals(5, server.requestCount)
    }

    @Test
    fun catalogsAndListsAreGroupedIntoCinemaSections() = runBlocking {
        backend.addonInstall(url("/estantes/manifest.json"))
        backend.addonListCreate("Minha lista", url("/estantes.m3u"))
        val found = backend.addonCatalogs()
        assertEquals(
            listOf("alta" to "anime", "kd" to "dorama", "b" to "novela", "filmes" to "movie", "series" to "series", "anime" to "anime"),
            found.catalogs.map { it.id to it.section },
        )
        // Fileira que só responde a busca (Novelas) não faz a seção existir.
        assertEquals(listOf("Animes" to 2, "Doramas" to 1), found.sections.map { it.label to it.rows })
        val shelf = backend.addonCatalog(found.catalogs.last())
        assertEquals(listOf("series" to "Robôs", "movie" to "Filme Animado"), shelf.items.map { it.type to it.name })
        assertTrue(backend.addonCatalog(found.catalogs.last().copy(id = "outra")).items.isEmpty())
    }

    @Test
    fun subtitlesAreDownloadedAsUtf8FilesPortugueseFirst() = runBlocking {
        backend.addonInstall(url("/addon/manifest.json"))
        val shared = backend.addonSubtitles("movie", "sx:1")
        assertEquals(listOf("por", "eng"), shared.map { it.lang })
        val tracks = backend.subtitleTracks(shared + AddonSubtitle(url("/nao-existe.srt"), "es"))
        assertEquals(2, tracks.size)
        val srt = File(java.net.URI(tracks.getValue(url("/legenda.srt"))))
        assertTrue(srt.name.endsWith(".srt"))
        assertTrue(srt.readText().contains("Ação"))
        assertTrue(tracks.getValue(url("/legenda-en.vtt")).endsWith(".vtt"))
        assertEquals("Ação", LocalAddonBackend.decodeSubtitle(byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + "Ação".toByteArray()))
    }

    @Test
    fun configurationAdultAndManagement() = runBlocking {
        try {
            backend.addonInstall(url("/cfg/manifest.json"))
            fail("addon que exige configuração não instala")
        } catch (error: AddonNeedsConfiguration) {
            assertEquals(url("/cfg/configure"), error.configureUrl)
        }
        backend.addonInstall(url("/adulto/manifest.json"))
        // Adulto instalado fica de fora até ser liberado.
        assertTrue(backend.addonCatalogs().catalogs.isEmpty())
        backend.addonInstall(url("/addon/manifest.json"))
        assertEquals(url("/addon/configure"), backend.addonConfigure("org.exemplo.sintetico"))
        backend.addonSetEnabled("org.exemplo.sintetico", false)
        assertTrue(backend.addonCatalogs().catalogs.isEmpty())
        assertEquals(AddonCatalogRow("x", "movie", "y").let { backend.addonCatalog(it).error }, "addon não instalado")
        backend.addonRemove("org.exemplo.sintetico")
        assertEquals(listOf("org.exemplo.adulto"), backend.addonsInstalled().addons.map { it.id })
        try { backend.addonRemove("nada"); fail() } catch (_: AddonContractException) {}
        try { backend.addonConfigure("nada"); fail() } catch (_: AddonContractException) {}
    }

    @Test
    fun registryWritesDoNotOverwriteEachOther() {
        registry.put(LocalAddon(key = "lista.a", base = "https://a.exemplo.invalid/a.m3u", manifest = "", kind = "m3u", name = "A"))
        registry.put(LocalAddon(key = "lista.b", base = "https://b.exemplo.invalid/b.m3u", manifest = "", kind = "m3u", name = "B"))
        // A releitura de A grava enquanto o usuário remove B: sem a trava, a
        // gravação de A levava de volta a lista inteira que tinha lido, com B.
        lateinit var removal: Thread
        registry.update("lista.a") { current ->
            removal = Thread { registry.remove("lista.b") }.also { it.start() }
            removal.join(300)
            current.copy(failures = 3)
        }
        removal.join()
        assertEquals(listOf("lista.a"), registry.all().map { it.key })
        assertEquals(3, registry.get("lista.a")!!.failures)
    }

    @Test
    fun listAndXtreamAccountLiveOnTheDevice() = runBlocking {
        backend.addonListCreate("Minha lista", url("/lista.m3u"))
        val base = server.url("/").toString().trimEnd('/')
        backend.addonAccountCreate("Conta", base, "u", "s&nha")
        assertEquals("/lista.m3u", server.takeRequest().url.encodedPath)
        val account = server.takeRequest().url
        assertEquals("/get.php", account.encodedPath)
        assertEquals("s&nha", account.queryParameter("password"))
        assertEquals("m3u_plus", account.queryParameter("type"))

        val installed = backend.addonsInstalled()
        assertEquals(setOf("m3u", "xtream"), installed.lists.values.map { it.kind }.toSet())
        assertEquals(1, installed.lists.values.first().series)
        // A senha não sai do registro cifrado.
        assertFalse(installed.toString().contains("s&nha"))
        val rows = backend.addonCatalogs().catalogs.filter { it.addon_name == "Minha lista" }
        assertEquals(listOf("canais", "filmes", "series"), rows.map { it.id })
        val channel = backend.addonCatalog(rows[0]).items.single()
        val streams = backend.addonStreams("tv", channel.id, "", "")
        assertEquals("http://live.exemplo.invalid/um.ts", streams.single().url)
        assertTrue(streams.single().playable)
        val series = backend.addonCatalog(rows[2]).items.single()
        val meta = backend.addonMeta("series", series.id)!!
        assertEquals(1, meta.videos.size)
        val copies = backend.addonStreams("series", meta.videos[0].id, "", "")
        assertEquals(2, copies.size)
        assertEquals("HD", copies.first { it.url.endsWith("11b.mp4") }.quality)
        assertEquals("dub", backend.addonStreams("movie", backend.addonCatalog(rows[1]).items.single().id, "", "").single().audio)
        // A lista e a conta trazem o mesmo canal: uma fileira de cada.
        assertEquals(listOf("Canal Um", "Canal Um"), backend.addonSearch("canal").rows.map { it.items.single().name })
        assertTrue(backend.addonSubtitles("tv", channel.id).isEmpty())
        assertNull(backend.addonMeta("tv", "lista:0123456789:tv:0000000000000000"))

        // Releitura em segundo plano depois de 12 horas.
        now += LocalAddonBackend.REFRESH_MILLIS + 1
        val before = server.requestCount
        backend.addonCatalogs()
        // A releitura roda em segundo plano: num runner carregado o prazo antigo,
        // de 1 s, vencia antes dos dois pedidos e reprovava o CI sem motivo.
        val deadline = System.nanoTime() + 20_000_000_000L
        while (server.requestCount < before + 2 && System.nanoTime() < deadline) Thread.sleep(20)
        assertTrue("releitura em segundo plano: ${server.requestCount - before} de 2 pedidos", server.requestCount >= before + 2)

        val id = installed.lists.keys.first()
        backend.addonRemove(id)
        assertEquals(1, backend.addonsInstalled().lists.size)
        try {
            backend.addonListCreate("Vazia", url("/vazia.m3u"))
            fail("lista vazia")
        } catch (_: AddonContractException) {}
        assertEquals(1, backend.addonsInstalled().lists.size)
        try { backend.addonListCreate("", url("/lista.m3u")); fail() } catch (_: IllegalArgumentException) {}
        try { backend.addonAccountCreate("C", "$base/caminho", "u", "p"); fail() } catch (_: IllegalArgumentException) {}
        try { backend.addonAccountCreate("C", base, "", "p"); fail() } catch (_: IllegalArgumentException) {}
    }

    @Test
    fun xtreamMovieSheetComesFromThePanelOnlyForAccounts() = runBlocking {
        val base = server.url("/").toString().trimEnd('/')
        backend.addonAccountCreate("Conta", base, "u", "s&nha")
        backend.addonListCreate("Lista", url("/lista.m3u"))
        val rows = backend.addonCatalogs().catalogs
        val account = backend.addonCatalog(rows.single { it.addon_name == "Conta" && it.id == "filmes" }).items.single()
        val before = server.requestCount
        val meta = backend.addonMeta("movie", account.id)!!
        // ADD-22: sinopse e capa do painel (`get_vod_info`), com a senha codificada.
        assertEquals("Sinopse sintética.", meta.description)
        assertEquals("http://img.exemplo.invalid/filme.jpg", meta.poster)
        assertEquals(before + 1, server.requestCount)
        // Lista M3U comum não chama painel nenhum.
        val plain = backend.addonCatalog(rows.single { it.addon_name == "Lista" && it.id == "filmes" }).items.single()
        val calls = server.requestCount
        assertEquals("", backend.addonMeta("movie", plain.id)!!.description)
        assertEquals(calls, server.requestCount)

        assertEquals(Triple("http://p.exemplo.net:8080", "u", "s%26nha"), LocalAddonBackend.xtreamAccount("http://p.exemplo.net:8080/get.php?username=u&password=s%26nha&type=m3u_plus"))
        assertNull(LocalAddonBackend.xtreamAccount("http://p.exemplo.net/lista.m3u?username=u&password=p"))
        assertNull(LocalAddonBackend.xtreamAccount("http://p.exemplo.net/get.php?username=u"))
        assertNull(LocalAddonBackend.xtreamAccount("nada"))
    }

    @Test
    fun aSaimoFolderPastedAsAListBringsChannelsRadiosAndSources() = runBlocking {
        // ADD-22: o formulário só tem lista e conta; a pasta é lida como Saimo.
        backend.addonListCreate("Saimo", url("/saimo/"))
        val installed = backend.addonsInstalled()
        assertEquals(listOf("saimo"), installed.lists.values.map { it.kind })
        assertEquals(2, installed.lists.values.single().live)
        val row = backend.addonCatalogs().catalogs.single { it.addon_name == "Saimo" }
        val items = backend.addonCatalog(row).items
        assertEquals(listOf("Canal Saimo", "Rádio Saimo"), items.map { it.name })
        val streams = backend.addonStreams("tv", items[0].id, "", "")
        assertEquals(listOf("Canal Saimo · Full HD", "Canal Saimo"), streams.map { it.title })
        // O seletor de fontes mostra o rótulo da fonte; sem rótulo, o nome da lista.
        assertEquals(listOf("Full HD", "Saimo"), streams.map { it.name })
        assertEquals(listOf("https://live.exemplo.net/a.m3u8", "https://live.exemplo.net/b.mpd"), streams.map { it.url })
        assertEquals(mapOf("0a".repeat(16) to "f5".repeat(16)), streams[1].clear_keys)
        assertTrue(streams[0].clear_keys.isEmpty())

        // Pasta só com canais (sem rádios) também entra.
        backend.addonListCreate("Só canais", url("/so-canais/"))
        assertEquals(1, backend.addonsInstalled().lists.values.single { it.live == 1 }.live)
        // Pasta sem nada do Saimo: fica o erro da lista, e nada é criado.
        try { backend.addonListCreate("Nada", url("/pasta-vazia/")); fail() } catch (error: AddonNetException) {
            assertEquals("http_404", error.category)
        }
        assertEquals(2, backend.addonsInstalled().lists.size)
        // Pasta só com o acervo: o aparelho diz por que não entra.
        try { backend.addonListCreate("Acervo", url("/so-acervo/")); fail() } catch (error: AddonContractException) {
            assertTrue("só entra pelo servidor" in error.message.orEmpty())
        }
        assertEquals(2, backend.addonsInstalled().lists.size)
        assertTrue(LocalAddonBackend.isFolderUrl("https://x.exemplo.net"))
        assertTrue(LocalAddonBackend.isFolderUrl("https://x.exemplo.net/a/"))
        assertFalse(LocalAddonBackend.isFolderUrl("https://x.exemplo.net/a/lista.m3u"))
        assertFalse(LocalAddonBackend.isFolderUrl("https://x.exemplo.net/a/?x=1"))
    }

    @Test
    fun theNetworkGuardBlocksTheHouseUnlessAllowed() = runBlocking {
        allowLocal = false
        for (target in listOf(url("/addon/manifest.json"), "https://127.0.0.1/manifest.json", "https://[::1]/m", "https://tv.local/m")) {
            try {
                backend.addonInstall(target)
                fail("rede local bloqueada: $target")
            } catch (error: AddonNetException) {
                assertEquals("blocked", error.category)
            }
        }
        allowLocal = true
        val net = AddonNet({ allowLocal })
        allowLocal = false
        // Redirecionamento para a rede da casa também é barrado.
        try { AddonNet({ false }, resolver = { listOf(InetAddress.getByName("203.0.113.5")) }).check("http://x.invalid/") ; fail() } catch (error: AddonNetException) { assertEquals("blocked", error.category) }
        allowLocal = true
        try { net.get(url("/volta"), 1000); fail() } catch (error: AddonNetException) { assertTrue(error.category in setOf("blocked", "network", "timeout")) }
        try { net.get(url("/grande"), 1000); fail() } catch (error: AddonNetException) { assertEquals("too_large", error.category) }
        try { net.get(url("/nada"), 1000); fail() } catch (error: AddonNetException) { assertEquals("http_404", error.category) }
        try { net.check("ftp://x"); fail() } catch (error: AddonNetException) { assertEquals("invalid", error.category) }
        // Android 17 com a permissão de rede local negada: a falha diz o motivo, não "não respondeu".
        val denied = AddonNet({ true }, localPermitted = { false })
        try { denied.get("http://127.0.0.1:1/lista.m3u", 1000, timeoutSeconds = 3, allowHttp = true, who = NetTarget.LIST); fail() } catch (error: AddonNetException) {
            assertEquals("local_permission", error.category)
            assertEquals(AddonNet.LOCAL_PERMISSION_MESSAGE, error.message)
        }
        // Com a permissão, a mesma falha fala de quem não respondeu: a lista ou o addon.
        try { net.get("http://127.0.0.1:1/lista.m3u", 1000, timeoutSeconds = 3, allowHttp = true, who = NetTarget.LIST); fail() } catch (error: AddonNetException) {
            assertEquals("não foi possível conectar ao servidor da lista", error.message)
        }
        try { net.get("http://127.0.0.1:1/manifest.json", 1000, timeoutSeconds = 3); fail() } catch (error: AddonNetException) {
            assertEquals("não foi possível conectar ao addon", error.message)
        }
        assertEquals("o servidor recusou o acesso: confira usuário e senha (HTTP 401)", AddonNet.httpMessage(NetTarget.LIST, 401))
        assertEquals("o servidor da lista respondeu HTTP 500", AddonNet.httpMessage(NetTarget.LIST, 500))
        assertEquals("o addon respondeu HTTP 401", AddonNet.httpMessage(NetTarget.ADDON, 401))
        assertFalse(LocalNetworkPermission.needed(36))
        assertTrue(LocalNetworkPermission.needed(37))
        assertEquals("Liberar rede local", com.streamworks.android.ui.localNetworkLabel(allowed = false, permitted = false))
        assertEquals("Rede local bloqueada pelo Android", com.streamworks.android.ui.localNetworkLabel(allowed = true, permitted = false))
        assertEquals("Rede local liberada", com.streamworks.android.ui.localNetworkLabel(allowed = true, permitted = true))
        try { net.check("https://u:p@x.invalid/"); fail() } catch (error: AddonNetException) { assertEquals("invalid", error.category) }
        for (address in listOf("127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.1", "100.64.0.1", "169.254.1.1", "0.0.0.0", "fd00::1", "::1", "::ffff:192.168.1.1")) {
            assertTrue(address, AddonNet.isPrivate(InetAddress.getByName(address)))
        }
        for (address in listOf("203.0.113.5", "8.8.8.8", "2001:db8::1")) assertFalse(address, AddonNet.isPrivate(InetAddress.getByName(address)))
        assertTrue(AddonNet.isLocalHost("LOCALHOST."))
        assertFalse(AddonNet.isLocalHost("addon.exemplo.invalid"))
        assertFalse(AddonNet.isLocalHost("203.0.113.5"))
    }

    @Test
    fun helpersMatchTheServer() {
        assertEquals("Português", LocalAddonBackend.languageLabel("pt-BR"))
        assertEquals(99, LocalAddonBackend.languageRank("xx"))
        assertNull(LocalAddonBackend.listRef("sx:1"))
        assertNull(LocalAddonBackend.listRef("lista:0123456789:radio:0000000000000000"))
        assertEquals(Triple("0123456789", "ep", "0000000000000000"), LocalAddonBackend.listRef("lista:0123456789:ep:0000000000000000"))
        val sorted = LocalAddonBackend.sortStreams(
            listOf(
                AddonStream(title = "a", quality = "HD", audio = "leg", playable = true),
                AddonStream(title = "b", quality = "HD", audio = "dub", playable = true),
                AddonStream(title = "c", quality = "4K", playable = false),
            ),
            audio = "dub", binge = "",
        )
        assertEquals(listOf("b", "a", "c"), sorted.map { it.title })
        try { LocalAddonBackend.listUrl("nada"); fail() } catch (_: IllegalArgumentException) {}
    }
}
