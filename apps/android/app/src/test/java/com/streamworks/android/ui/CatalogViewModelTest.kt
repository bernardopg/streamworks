package com.streamworks.android.ui

import android.app.Application
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.lifecycle.viewModelScope
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.awaitMain
import com.streamworks.android.catalog.Channel
import com.streamworks.android.catalog.ChannelGroup
import com.streamworks.android.catalog.ChannelVariant
import com.streamworks.android.catalog.IndexCapability
import com.streamworks.android.catalog.PublishedCatalogClient
import com.streamworks.android.catalog.SourceSpec
import com.streamworks.android.data.ADDON_ID_PREFIX
import com.streamworks.android.data.ControlRoomEndpoint
import com.streamworks.android.data.GuideEntry
import com.streamworks.android.data.GuideInfo
import com.streamworks.android.data.LiveRow
import com.streamworks.android.data.ScopeSync
import com.streamworks.android.data.VodTitle
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import mockwebserver3.Dispatcher
import com.streamworks.android.data.PreferencesDocument
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.shadows.ShadowNetworkCapabilities
import java.security.MessageDigest
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * COV-09: o estado da tela principal contra um servidor local. O modo sem
 * servidor usa fontes do próprio teste, nunca as embarcadas.
 */
@RunWith(AndroidJUnit4::class)
class CatalogViewModelTest {
    private class Asked(val path: String, val query: String, val token: String?, val body: String)

    private val app = ApplicationProvider.getApplicationContext<Application>()
    private val server = MockWebServer()
    private val asked = CopyOnWriteArrayList<Asked>()
    private val answers = ConcurrentHashMap<String, (Asked) -> MockResponse>()
    private val opened = mutableListOf<CatalogViewModel>()
    private val base get() = server.url("/").toString()

    @Before
    fun setUp() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val seen = Asked(
                    request.url.encodedPath, request.url.query.orEmpty(),
                    request.headers["Authorization"], request.body?.utf8().orEmpty(),
                )
                asked += seen
                return answers[seen.path]?.invoke(seen) ?: status(404)
            }
        }
        server.start()
        // Rede validada: sem isto a sincronização espera até 20 s por uma.
        val connectivity = app.getSystemService(ConnectivityManager::class.java)
        val capabilities = ShadowNetworkCapabilities.newInstance()
        shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
        shadowOf(capabilities).addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        shadowOf(connectivity).setNetworkCapabilities(connectivity.activeNetwork, capabilities)
    }

    @After
    fun tearDown() {
        opened.forEach { it.viewModelScope.cancel() }
        server.close()
    }

    private fun status(code: Int) = MockResponse.Builder().code(code).build()
    private fun ok(body: String) = MockResponse.Builder().code(200).body(body).build()
    private fun answer(path: String, body: String) { answers[path] = { ok(body) } }
    private fun fixture(name: String) = javaClass.getResource("/channel-index/$name")!!.readText()
    private fun count(path: String) = asked.count { it.path == path }

    /** Canais publicados como `id to título`, todos em `news`. */
    private fun publish(run: String, vararg channels: Pair<String, String>) {
        val groups = channels.joinToString(",") { (id, title) ->
            val variant = """{"id":"$id","title":"$title","url":"https://fixture.invalid/$id.m3u8","tvg_id":"$id.br"}"""
            """{"key":"$id","display_name":"$title","brand":"","primary":$variant,"variants":[$variant]}"""
        }
        val chunk = """{"contract":"${PublishedCatalogClient.V2_CHUNK_CONTRACT}","run_id":"$run","category":"news","page":0,"groups":[$groups],"brands":[]}"""
        val hash = MessageDigest.getInstance("SHA-256").digest(chunk.toByteArray()).joinToString("") { "%02x".format(it) }
        val path = "/api/catalog-v2/chunks/$run/news-0.json"
        answer(path, chunk)
        answer(
            "/api/catalog-v2/manifest",
            """{"ok":true,"contract":"${PublishedCatalogClient.V2_MANIFEST_CONTRACT}","run_id":"$run",""" +
                """"snapshot":{"builtAt":7,"sourceCount":2,"channelCount":${channels.size},"categories":[{"slug":"news","title":"Notícias","count":${channels.size}}]},""" +
                """"chunks":[{"id":"news-0","category":"news","page":0,"bytes":${chunk.toByteArray().size},"sha256":"$hash","path":"$path"}]}""",
        )
    }

    private fun preferences(updatedAt: Long, favorites: String = "", history: String = "") =
        """{"ok":true,"preferences":{"updated_at":$updatedAt,"vod_progress":{"x":1},"favorites":[$favorites],"history":[$history]}}"""

    /**
     * Sem servidor e sem [sources], a sincronização insiste por 14 s (2 + 4 + 8)
     * antes de desistir: nesse modo, nunca espere por `!isSyncing`. A espera só
     * passaria se olhasse antes de a primeira tentativa começar.
     */
    private fun open(vararg sources: SourceSpec): CatalogViewModel =
        CatalogViewModel(app, null) { sources.toList() }.also { opened += it }

    /** App já ligado ao servidor local, com um catálogo na tela. */
    private fun connected(): CatalogViewModel {
        if (!answers.containsKey(MANIFEST)) publish("run-1", "c1" to "Canal Um", "c2" to "Canal Dois")
        ControlRoomEndpoint(app).save(base, allowCleartext = true).onFailure { throw it }
        return open().also { settled(it) }
    }

    /** Ligado e com token de aparelho: sem ele os favoritos nem são pedidos. */
    private fun paired(): CatalogViewModel = connected().also { vm ->
        vm.saveControlRoomUrl(base, allowCleartext = true, token = TOKEN)
        awaitMain("token guardado") { vm.catalogTokenConfigured.value && vm.preferencesSync.value != null }
        settled(vm)
    }

    /** Primeira sincronização feita e a sonda do índice respondida. */
    private fun settled(vm: CatalogViewModel) = awaitMain("catálogo na tela") {
        vm.snapshot.value != null && !vm.isSyncing && !vm.indexProbing.value && vm.indexCapability.value != null
    }

    private fun titles(vm: CatalogViewModel) =
        vm.snapshot.value?.groupsByCategory?.values?.flatten()?.map { it.display_name }.orEmpty()

    private fun CatalogViewModel.watch(vararg flows: Flow<*>) = flows.forEach { viewModelScope.launch { it.collect {} } }

    @OptIn(ExperimentalCoroutinesApi::class) // getCompleted
    private fun <T> CatalogViewModel.result(what: String, block: suspend () -> T): T {
        val pending: Deferred<T> = viewModelScope.async { block() }
        awaitMain(what) { pending.isCompleted }
        return pending.getCompleted()
    }

    private fun variant(id: String, url: String = "https://fixture.invalid/$id.m3u8", tvg: String = "", quality: String = "SD") =
        ChannelVariant(id, "Título $id", url, tvg_id = tvg, quality = quality)

    private fun group(key: String, vararg variants: ChannelVariant) =
        ChannelGroup(key, "Título $key", "", primary = variants[0], variants = variants.toList(), variant_count = variants.size)

    private fun titleSources(vararg urls: String) =
        """{"ok":true,"items":[${urls.joinToString(",") { """{"id":"s-${it.length}","url":"$it"}""" }}]}"""

    // ---- Servidor e escopo ---------------------------------------------------

    @Test
    fun savingAServerSendsTheTokenAndBringsItsCatalogAndFavorites() {
        publish("run-1", "c1" to "Canal Um")
        answer(
            "/api/preferences",
            preferences(50, """{"key":"k","channel":{"id":"c1","title":"Canal Um","url":"https://fixture.invalid/c1.m3u8"}}"""),
        )
        val vm = open()

        vm.saveControlRoomUrl("ftp://fixture.invalid", allowCleartext = true)
        awaitMain("endereço recusado") { vm.endpointError.value != null }
        assertEquals("", vm.controlRoomUrl.value)
        assertTrue(asked.isEmpty())

        vm.saveControlRoomUrl(base, allowCleartext = true, token = TOKEN)
        awaitMain("favoritos do Hub") { vm.preferencesSync.value != null }

        assertNull(vm.endpointError.value)
        assertTrue(vm.catalogTokenConfigured.value)
        assertEquals(listOf("Canal Um"), titles(vm))
        assertEquals("Favoritos atualizados a partir do Hub", vm.preferencesSync.value)
        assertTrue(vm.isFavorite("c1"))
        assertEquals(50, vm.prefs.updatedAt.value)
        assertTrue(asked.all { it.token == "Bearer $TOKEN" })
    }

    @Test
    fun aRefusedTokenKeepsTheCurrentServer() {
        val vm = connected()
        val before = vm.controlRoomUrl.value

        vm.saveControlRoomUrl("https://fixture.invalid", allowCleartext = false, token = "com espaço\n")
        awaitMain("token recusado") { vm.endpointError.value != null }

        assertEquals(before, vm.controlRoomUrl.value)
        assertFalse(vm.catalogTokenConfigured.value)
        assertEquals(listOf("Canal Um", "Canal Dois"), titles(vm))
    }

    @Test
    fun leavingTheServerForgetsTheTokenAndUsesTheDeviceSources() {
        val vm = paired()
        // O endereço muda sem token novo: o da máquina anterior não vai junto.
        asked.clear()
        vm.saveControlRoomUrl(server.url("/outra/").toString(), allowCleartext = true)
        awaitMain("servidor sem catálogo") {
            !vm.catalogTokenConfigured.value && asked.any { it.path.startsWith("/outra/") } && !vm.isSyncing && !vm.indexProbing.value
        }
        assertTrue(asked.all { it.token == null })

        vm.clearControlRoomUrl()
        awaitMain("sem servidor") { vm.controlRoomUrl.value.isEmpty() }
        asked.clear()
        vm.syncPreferences()
        vm.retryIndexProbe()
        awaitMain("nada a pedir") { vm.indexCapability.value == null }
        assertTrue(asked.isEmpty())
    }

    @Test
    fun standaloneBuildsTheCatalogFromTheDeviceSources() {
        answer("/lista.m3u", "#EXTM3U\n#EXTINF:-1 group-title=\"Notícias\",Canal Local\nhttps://fixture.invalid/l.m3u8\n")
        val vm = open(SourceSpec(name = "lista", url = server.url("/lista.m3u").toString(), group = "brasil"))
        awaitMain("catálogo local") { "Canal Local" in titles(vm) && !vm.isSyncing }
        assertEquals("embedded", vm.snapshot.value?.origin)
        assertNull("sem servidor não há sonda do índice", vm.indexCapability.value)
        assertEquals(listOf("/lista.m3u"), asked.map { it.path })
    }

    @Test
    fun changingTheScopeSyncsAgainAndSaysWhenItFailed() {
        val vm = connected()
        val manifests = count(MANIFEST)
        vm.setCatalogScope(vm.catalogScope.value)
        awaitMain("mesmo escopo") { vm.scopeSync.value == ScopeSync.NONE }
        assertEquals("nada mudou: nenhum pedido", manifests, count(MANIFEST))

        answers[MANIFEST] = { status(503) }
        vm.setCatalogScope("BR")
        awaitMain("troca com falha") { vm.scopeSync.value == ScopeSync.FAILED }
        assertEquals("BR", vm.catalogScope.value)
        assertTrue(asked.any { it.path == MANIFEST && it.query == "country=BR" })
        assertEquals("o catálogo anterior continua", 2, titles(vm).size)

        // A sincronização comum apaga o aviso da troca.
        publish("run-2", "c3" to "Canal Três")
        vm.sync()
        assertEquals(ScopeSync.NONE, vm.scopeSync.value)
        awaitMain("catálogo novo") { titles(vm) == listOf("Canal Três") }
    }

    @Test
    fun scopeWithoutServerIsOnlyRemembered() {
        val vm = open()
        vm.setCatalogScope("BR")
        awaitMain("gravado") { vm.catalogScope.value == "BR" }
        assertEquals(ScopeSync.NONE, vm.scopeSync.value)
        assertTrue(asked.isEmpty())
    }

    // ---- Favoritos e recentes ------------------------------------------------

    @Test fun progressStaysWithItsServerAcrossDisconnectAndFirstPairing() {
        val endpoint = ControlRoomEndpoint(app)
        val device = com.streamworks.android.player.PlaybackProgress(app)
        device.save(listOf("vod:vod_offline"), 37000, 120000)
        endpoint.save(base, true).getOrThrow()
        assertTrue(device.shared.pending().isEmpty())
        assertEquals(37000L, device.read("vod:vod_offline"))
        device.save(listOf("vod:vod_a"), 42000, 120000)
        device.shared.merge(kotlinx.serialization.json.Json.parseToJsonElement(
            """{"vod_remote":{"updated_at":1,"duration":120,"position":50}}""",
        ) as kotlinx.serialization.json.JsonObject)
        endpoint.clear()
        assertTrue(device.shared.pending().isEmpty())
        endpoint.save(base + "other", true).getOrThrow()
        assertTrue(device.shared.pending().isEmpty())
        assertEquals(42000L, device.read("vod:vod_a"))
        assertEquals(0L, device.read("vod:vod_remote"))
        endpoint.save(base, true).getOrThrow()
        assertEquals(setOf("vod_a"), device.shared.pending().keys)
        assertEquals(50000L, device.read("vod:vod_remote"))
    }

    @Test fun restartingOrFinishingAfterPairingUsesThePointWatchedOffline() {
        val endpoint = ControlRoomEndpoint(app)
        val device = com.streamworks.android.player.PlaybackProgress(app)
        val (restarted, finished) = listOf("vod:vod_restart", "vod:vod_done")
        device.save(listOf(restarted), 42000, 120000)
        device.save(listOf(finished), 119000, 120000)
        endpoint.save(base, true).getOrThrow()
        assertEquals(42000L, device.claim(restarted, emptyList()))
        device.save(listOf(restarted), 0, 120000)
        device.save(listOf(finished), 119000, 120000)
        assertEquals(0L, com.streamworks.android.player.PlaybackProgress(app).read(restarted))
        // O que aconteceu depois do pareamento chega ao servidor.
        assertEquals(setOf("vod_restart", "vod_done"), device.shared.pending().keys)
        endpoint.clear()
        assertEquals(0L, com.streamworks.android.player.PlaybackProgress(app).read(restarted))
    }

    @Test fun sourcesOfOneServerSayNothingAboutAnother() {
        val endpoint = ControlRoomEndpoint(app)
        val device = com.streamworks.android.player.PlaybackProgress(app)
        endpoint.save("http://um.invalid", true).getOrThrow()
        device.save(listOf("vod:vod_first", "vod:vod_second"), 42000, 120000)
        endpoint.save(base, true).getOrThrow()
        // Aqui `vod_second` é outro título, com o ponto dele.
        val row = """{"vod_second":{"position":55,"duration":120,"finished":false,"updated_at":100}}"""
        device.shared.merge(kotlinx.serialization.json.Json.parseToJsonElement(row) as kotlinx.serialization.json.JsonObject)
        device.save(listOf("vod:vod_first"), 0, 120000)
        assertEquals(setOf("vod_first"), device.shared.pending().keys)
        assertEquals(55000L, device.read("vod:vod_second"))
    }

    @Test fun repairingCancelsThePreviousPreferencesRead() {
        val path = "/api/preferences"
        answer(path, preferences(0))
        val vm = paired()
        val release = java.util.concurrent.CountDownLatch(1)
        val started = java.util.concurrent.CountDownLatch(1)
        answers[path] = {
            started.countDown()
            release.await(10, java.util.concurrent.TimeUnit.SECONDS)
            ok("""{"ok":true,"preferences":{"updated_at":0,"progress":{"vod_old":{"position":42,"duration":120,"updated_at":1}}}}""")
        }
        val old = vm.syncPreferences()
        try {
            awaitMain("pedido anterior") { started.count == 0L }
            answer(path, preferences(0))
            vm.saveControlRoomUrl(base, true, TOKEN)
            awaitMain("cancelamento do pedido anterior") { old.isCancelled }
        } finally {
            release.countDown()
        }
        settled(vm)
        assertEquals(0L, com.streamworks.android.player.PlaybackProgress(app).read("vod:vod_old"))
    }

    @Test fun standalonePrunesWithoutCallingPending() {
        open()
        shadowOf(android.os.Looper.getMainLooper()).idle()
        val device = com.streamworks.android.player.PlaybackProgress(app)
        device.save(listOf("vod:vod_0"), 42000, 120000)
        val initial = System.currentTimeMillis()
        awaitMain("data distinta") { System.currentTimeMillis() > initial }
        for (index in 1..1000) device.save(listOf("vod:vod_$index"), 42000, 120000)
        awaitMain("poda local") { device.shared.latest(listOf("vod:vod_0")) == null }
        assertEquals(42000L, device.read("vod:vod_1000"))
    }

    @Test
    fun foregroundAndPauseUseThePreferencesRouteWithoutTouchingFavorites() {
        val path = "/api/preferences"
        answer(path, preferences(0))
        val vm = paired()
        val store = com.streamworks.android.player.PlaybackProgress(app)
        answers[path] = { request ->
            if (request.body.isEmpty()) {
                ok("""{"ok":true,"preferences":{"updated_at":0,"progress":{"vod_a":{"position":42.1,"duration":120,"updated_at":42}}}}""")
            } else ok(request.body.replaceFirst("{", """{"ok":true,"""))
        }
        vm.libraryVisible.value = true
        awaitMain("posição ao voltar") { store.read("vod:vod_a") == 42100L }
        store.save(listOf("vod:vod_a"), 61000, 120000)
        awaitMain("confirmação da pausa") { store.shared.pending().isEmpty() }
        val post = asked.last { it.path == path && it.body.isNotEmpty() }
        assertTrue(post.body.startsWith("""{"progress":{"vod_a":"""))
        assertTrue(""""position":61.0""" in post.body)
        assertFalse("favorites" in post.body)
        vm.libraryVisible.value = false
    }

    @Test
    fun localFavoritesGoToTheHubAndKeepWhatItAlreadyHad() {
        answer("/api/preferences", preferences(0))
        val vm = paired()
        answers["/api/preferences"] = { request ->
            if (request.body.isEmpty()) ok(preferences(1)) else ok(request.body.replaceFirst("{", """{"ok":true,"""))
        }
        vm.toggleFavorite(Channel("c1", "Canal Um", "https://fixture.invalid/c1.m3u8"))

        // Nenhum pedido explícito: a mudança local espera 2 s e vai sozinha.
        awaitMain("envio") { vm.preferencesSync.value == "Favoritos enviados ao Hub" }
        val sent = asked.last { it.path == "/api/preferences" }.body
        assertTrue(sent, "\"id\":\"c1\"" in sent && "\"vod_progress\":{\"x\":1}" in sent)

        answers["/api/preferences"] = { ok(preferences(vm.prefs.updatedAt.value)) }
        vm.syncPreferences()
        awaitMain("em dia") { vm.preferencesSync.value == "Favoritos em dia com o Hub" }
        assertTrue(vm.isFavorite("c1"))
    }

    @Test
    fun aNewerDocumentInTheAnswerWinsOverTheLocalOne() {
        answer("/api/preferences", preferences(0))
        val vm = paired()
        val later = System.currentTimeMillis() + 3_600_000
        answers["/api/preferences"] = { request ->
            if (request.body.isEmpty()) ok(preferences(1))
            else ok(preferences(later, history = """{"id":"c2","title":"Canal Dois","url":"https://fixture.invalid/c2.m3u8"}"""))
        }
        vm.toggleFavorite(Channel("c1", "Canal Um", "https://fixture.invalid/c1.m3u8"))
        vm.syncPreferences()
        awaitMain("documento de outro aparelho") { vm.prefs.updatedAt.value == later }
        assertFalse(vm.isFavorite("c1"))
        assertEquals(listOf("c2"), vm.history.value.map { it.id })
    }

    /** Servidor com `revision`: só troca a lista de quem leu a atual, como `hub_preferences.save`. */
    private inner class SharedFavorites(var updatedAt: Long, vararg first: String) {
        @Volatile var ids = first.toList()
        /** Roda antes de cada envio ser julgado. */
        @Volatile var beforePost: () -> Unit = {}
        private val json = kotlinx.serialization.json.Json
        private fun revision() = "r" + ids.joinToString("-")
        private fun answer(saved: Boolean): MockResponse {
            val favorites = ids.joinToString(",") {
                """{"key":"$it","channel":{"id":"$it","title":"$it","url":"https://fixture.invalid/$it.m3u8"},"addedAt":1}"""
            }
            return ok("""{"ok":true,"saved":$saved,"revision":"${revision()}","preferences":{"updated_at":$updatedAt,"favorites":[$favorites],"history":[]}}""")
        }
        fun serve() {
            answers["/api/preferences"] = { request ->
                if (request.body.isEmpty()) answer(true) else {
                    beforePost()
                    val root = json.parseToJsonElement(request.body) as kotlinx.serialization.json.JsonObject
                    val sent = PreferencesDocument.parse(root["preferences"] as kotlinx.serialization.json.JsonObject)
                    val seen = (root["revision"] as? kotlinx.serialization.json.JsonPrimitive)?.content
                    val saved = seen == revision() && sent.updatedAt >= updatedAt
                    if (saved) { ids = sent.favorites.map { it.id }; updatedAt = sent.updatedAt }
                    answer(saved)
                }
            }
        }
    }

    private fun channel(id: String) = Channel(id, id, "https://fixture.invalid/$id.m3u8")

    @Test
    fun aLateDeviceKeepsTheFavoritesMadeElsewhere() {
        val shared = SharedFavorites(50, "c1", "c2").apply { serve() }
        val vm = paired()
        awaitMain("lista do servidor") { vm.isFavorite("c1") && vm.isFavorite("c2") }
        // Outro aparelho favorita um e tira outro; este só abriu um canal.
        shared.ids = listOf("c3", "c2")
        shared.updatedAt = 60
        vm.prefs.pushHistory(channel("c9"))
        vm.syncPreferences()
        awaitMain("envio") { vm.preferencesSync.value == "Favoritos enviados ao Hub" }
        assertEquals(listOf("c3", "c2"), shared.ids)
        assertEquals(listOf("c3", "c2"), vm.prefs.favorites.value.map { it.id })
        assertEquals(listOf("c9"), vm.history.value.map { it.id })
    }

    @Test
    fun aServerWithoutRevisionInBetweenLeavesNoOldListBehind() {
        val shared = SharedFavorites(50, "c1", "c2").apply { serve() }
        val vm = paired()
        awaitMain("lista do servidor") { vm.isFavorite("c1") }
        // O servidor volta à 1.28.0, e este aparelho desmarca o c1 nela.
        answers["/api/preferences"] = { request ->
            if (request.body.isEmpty()) ok(preferences(50)) else ok(request.body.replaceFirst("{", """{"ok":true,"""))
        }
        vm.toggleFavorite(channel("c1"))
        vm.syncPreferences()
        awaitMain("envio pela regra antiga") { vm.preferencesSync.value == "Favoritos enviados ao Hub" }
        // Outro aparelho favorita o c1 de novo, já no servidor atualizado.
        shared.updatedAt = vm.prefs.updatedAt.value + 1
        shared.serve()
        vm.syncPreferences()
        awaitMain("c1 de volta") { vm.isFavorite("c1") }
        assertEquals(listOf("c1", "c2"), shared.ids)
    }

    @Test
    fun aListChangedDuringTheSendIsJoinedAndSentAgain() {
        val shared = SharedFavorites(50, "c1").apply { serve() }
        val vm = paired()
        awaitMain("lista do servidor") { vm.isFavorite("c1") }
        var other = 0
        shared.beforePost = { if (other++ == 0) { shared.ids = listOf("c5") + shared.ids; shared.updatedAt++ } }
        vm.toggleFavorite(channel("c4"))
        vm.toggleFavorite(channel("c1"))
        vm.syncPreferences()
        awaitMain("envio") { vm.preferencesSync.value == "Favoritos enviados ao Hub" }
        assertEquals("a exclusão e os dois acréscimos valem", listOf("c4", "c5"), shared.ids)
        assertEquals(2, other)

        // Outro aparelho grava antes de todo envio: desiste por ora e nada se perde.
        shared.beforePost = { other++; shared.ids = listOf("n$other") + shared.ids; shared.updatedAt = Long.MAX_VALUE / 4 + other }
        val sent = other
        vm.toggleFavorite(channel("c6"))
        vm.syncPreferences()
        awaitMain("nova tentativa depois") { vm.preferencesSync.value?.startsWith("Favoritos mudando") == true }
        assertTrue("a mensagem só vem depois de três tentativas", other - sent >= 3)
        assertTrue(vm.isFavorite("c6"))
        shared.beforePost = {}
        vm.syncPreferences()
        awaitMain("chega depois") { "c6" in shared.ids }
        assertTrue(shared.ids.containsAll(listOf("c4", "c5", "n3", "n4", "n5")))
    }

    @Test
    fun aRefusedTokenStopsTheFavoritesUntilItIsReplaced() {
        val vm = connected()
        answers["/api/preferences"] = { status(403) }
        vm.saveControlRoomUrl(base, allowCleartext = true, token = TOKEN)
        awaitMain("recusa") { vm.preferencesSync.value?.contains("HTTP 403") == true }
        val requests = count("/api/preferences")
        vm.syncPreferences()
        vm.sync()
        awaitMain("fim da sincronização") { !vm.isSyncing }
        assertEquals("não insiste com o mesmo token", requests, count("/api/preferences"))

        answers["/api/preferences"] = { ok(preferences(90)) }
        vm.saveControlRoomUrl(base, allowCleartext = true, token = "swd_" + "b".repeat(43))
        awaitMain("token novo aceito") { vm.prefs.updatedAt.value == 90L }
    }

    @Test
    fun aLateRefusalOfTheOldTokenDoesNotStopTheNewOne() {
        val vm = connected()
        val fresh = "swd_" + "b".repeat(43)
        val replaced = CountDownLatch(1)
        answers["/api/preferences"] = { request ->
            if (request.token == "Bearer $fresh") ok(preferences(90))
            else { replaced.await(20, TimeUnit.SECONDS); status(403) }
        }
        vm.saveControlRoomUrl(base, allowCleartext = true, token = TOKEN)
        awaitMain("pedido com o token antigo") { count("/api/preferences") == 1 }
        vm.saveControlRoomUrl(base, allowCleartext = true, token = fresh)
        awaitMain("catálogo com o token novo") { asked.any { it.path == MANIFEST && it.token == "Bearer $fresh" } }
        replaced.countDown()
        awaitMain("recusa do antigo e aceite do novo") { vm.prefs.updatedAt.value == 90L }
        val requests = count("/api/preferences")
        vm.syncPreferences()
        awaitMain("segue sincronizando") { count("/api/preferences") > requests }
    }

    @Test
    fun aSyncQueuedBeforeTheServerChangedGoesToTheNewServer() {
        val vm = connected()
        val replaced = CountDownLatch(1)
        answers["/api/preferences"] = { replaced.await(20, TimeUnit.SECONDS); status(403) }
        answers["/outra/api/preferences"] = { ok(preferences(90)) }
        vm.saveControlRoomUrl(base, allowCleartext = true, token = TOKEN)
        awaitMain("pedido ao primeiro servidor") { count("/api/preferences") == 1 }
        vm.syncPreferences()
        vm.saveControlRoomUrl(server.url("/outra/").toString(), allowCleartext = true, token = "swd_" + "b".repeat(43))
        awaitMain("servidor trocado") { vm.controlRoomUrl.value.endsWith("/outra") }
        replaced.countDown()
        awaitMain("favoritos do servidor novo") { vm.prefs.updatedAt.value == 90L }
        val requests = count("/outra/api/preferences")
        vm.syncPreferences()
        awaitMain("segue sincronizando") { count("/outra/api/preferences") > requests }
        assertEquals("o servidor antigo não recebe outro pedido", 1, count("/api/preferences"))
    }

    @Test
    fun theCardHeartFollowsAnySourceOfTheCard() {
        val vm = connected()
        val card = group("g", variant("g1"), variant("g2"))
        vm.toggleFavorite(card.variants[1].toChannel())
        vm.toggleCardFavorite(card)
        assertTrue("a outra fonte era a favorita: o coração apaga", vm.favorites.value.isEmpty())
        vm.toggleCardFavorite(card)
        assertEquals(1, vm.favorites.value.size)
    }

    @Test
    fun libraryCardsComeFromTheCatalogWithoutAnIndex() {
        val vm = connected()
        vm.watch(vm.continueWatching, vm.favoriteCards)
        val channel = vm.snapshot.value!!.groupsByCategory.getValue("news").first()
        vm.play(channel)
        vm.toggleCardFavorite(channel)
        awaitMain("card do histórico") { vm.continueWatching.value.cards.map { it.display_name } == listOf("Canal Um") }
        awaitMain("card do favorito") { vm.favoriteCards.value.cards.map { it.display_name } == listOf("Canal Um") }
    }

    // ---- Índice de canais ----------------------------------------------------

    @Test
    fun aServerWithTheIndexPagesTheOpenCategory() {
        publish("run-sintetico", "c1" to "Canal Um")
        answer("/api/categories", fixture("categories.json"))
        answers["/api/channel-groups"] = { request ->
            ok(fixture(if ("offset=0" in request.query || "offset" !in request.query) "groups-all-esportes-p0.json" else "groups-all-esportes-p1.json"))
        }
        val vm = connected()
        assertTrue(vm.indexCapability.value is IndexCapability.Available)
        assertTrue(vm.indexCategories.value.any { it.slug == "esportes" })

        vm.selectCategory("esportes")
        awaitMain("primeira página") { vm.categoryPages.value?.loaded == true }
        val first = vm.categoryPages.value!!.cards.size
        assertTrue(first > 0)
        vm.onCategoryCardShown(first - 1)
        awaitMain("segunda página") { vm.categoryPages.value!!.cards.size > first }

        // Filtro de outra categoria não vale nesta; o da própria refaz a lista.
        val before = count("/api/channel-groups")
        val filters = vm.categoryPages.value!!.filters
        vm.filterCategory(filters.copy(category = "filmes", qualities = setOf("FHD")))
        vm.filterCategory(filters.copy(qualities = setOf("FHD")))
        awaitMain("lista filtrada") { vm.categoryPages.value?.filters?.qualities == setOf("FHD") && vm.categoryPages.value?.loaded == true }
        assertTrue(asked.drop(before).any { it.path == "/api/channel-groups" && "FHD" in it.query })

        vm.selectCategory("news")
        awaitMain("categoria fora do índice") { vm.categoryPages.value == null }
    }

    @Test
    fun askingForTheIndexAgainFindsARouteThatArrivedLater() {
        val vm = connected()
        assertFalse(vm.indexCapability.value is IndexCapability.Available)
        answer("/api/categories", fixture("categories.json"))
        vm.retryIndexProbe()
        awaitMain("índice encontrado") { vm.indexCapability.value is IndexCapability.Available }
    }

    // ---- Guia ----------------------------------------------------------------

    @Test
    fun guideShowsTheProgrammeOrTheReason() {
        val vm = connected()
        val withGuide = group("g", variant("g1", tvg = "um.br"))
        answer("/api/guide", """{"ok":true,"ready":true,"guide":{"UM.BR":{"now":{"title":"Jornal","start":1,"stop":2}}}}""")
        assertEquals("Jornal", (vm.result("guia") { vm.guideFor(withGuide) } as GuideInfo.Found).entry.now?.title)
        assertEquals("ids=um.br", asked.last().query)
        assertSame(GuideInfo.Unavailable, vm.result("sem tvg_id") { vm.guideFor(group("s", variant("s1"))) })
        val rail = vm.result("fileira") { vm.railGuide(listOf(withGuide, group("o", variant("o1", tvg = "outro.br")))) }
        assertEquals(setOf("g"), rail.keys)
        assertEquals(emptyMap<String, GuideEntry>(), vm.result("fileira sem tvg_id") { vm.railGuide(listOf(group("s", variant("s1")))) })

        answers["/api/guide"] = { status(503) }
        assertTrue(vm.result("falha") { vm.guideFor(withGuide) } is GuideInfo.Failed)
        assertTrue(vm.result("fileira sem rede") { vm.railGuide(listOf(withGuide)) }.isEmpty())
    }

    @Test
    fun withoutAServerThereIsNoGuide() {
        val vm = open()
        val channel = group("g", variant("g1", tvg = "um.br"))
        assertSame(GuideInfo.Unavailable, vm.result("guia") { vm.guideFor(channel) })
        assertTrue(vm.result("fileira") { vm.railGuide(listOf(channel)) }.isEmpty())
        val rows = mutableListOf<List<LiveRow>>()
        vm.result("fileiras do ar") { vm.liveRows("").collect(rows::add) }
        assertTrue(rows.isEmpty() && asked.isEmpty())
    }

    @Test
    fun liveRowsPutSportsFirstAndDisappearWhenTheServerCannotAnswer() {
        val vm = connected()
        fun item(id: String, at: String) =
            """{"group":{"key":"$id","display_name":"$id","country":"BR","variants":[{"id":"$id","title":"$id","url":"https://fixture.invalid/$id.m3u8","tvg_id":"$id","country":"BR"}]},"$at":{"title":"Programa"}}"""
        assertTrue(vm.result("sem rota") { vm.liveRows(base).first() }.isEmpty())
        answer(
            "/api/guide/now",
            """{"ok":true,"ready":true,"now":9,"sections":[{"slug":"noticias","title":"Notícias","live":[${item("n", "now")}]},""" +
                """{"slug":"esportes","live":[${item("e", "now")}],"upcoming":[${item("f", "next")}]}]}""",
        )
        assertEquals(
            listOf("Esportes no ar", "Esportes a seguir", "Notícias"),
            vm.result("fileiras") { vm.liveRows(base).first() }.map { it.title },
        )
    }

    // ---- Navegação e busca ---------------------------------------------------

    @Test
    fun openingOneAreaClosesTheOthers() {
        val vm = connected()
        vm.selectCategory("news")
        vm.selectSection("CNN")
        vm.showFavorites()
        assertEquals(HomeFocus.FAVORITES to null, vm.homeFocus.value to vm.selectedCategory.value)
        assertNull(vm.selectedSection.value)
        vm.showRecents()
        assertEquals(HomeFocus.RECENTS, vm.homeFocus.value)
        vm.selectCategory("news")
        assertNull(vm.homeFocus.value)
        vm.showLive()
        assertEquals(HomeFocus.LIVE to null, vm.homeFocus.value to vm.selectedCategory.value)

        vm.openSearch()
        vm.setQuery("canal")
        val series = VodTitle("s", "Série")
        vm.openSearchSeries(series)
        assertEquals("series" to series, vm.remoteDestination.value to vm.searchSeries)
        vm.openRemote("cinema")
        assertFalse("abrir o Cinema fecha a busca", vm.searchOpen.value)
        assertEquals("", vm.query.value)
        vm.closeRemote()
        assertNull(vm.remoteDestination.value)
        assertNull(vm.searchSeries)
    }

    @Test
    fun launcherShortcutsOpenTheirPlaceOnTouchAndOnTv() {
        val vm = connected()
        val card = group("g", variant("g1"))
        vm.openShortcut(null, FormFactor.PHONE)
        assertNull(vm.homeFocus.value)

        vm.openDetails(card)
        vm.openSearch()
        vm.openShortcut("cat:news", FormFactor.PHONE)
        assertEquals("news", vm.selectedCategory.value)
        assertNull(vm.details.value)
        assertFalse(vm.searchOpen.value)

        vm.openShortcut("recents", FormFactor.PHONE)
        assertEquals(HomeFocus.RECENTS, vm.homeFocus.value)
        vm.openShortcut("addons", FormFactor.TV)
        assertEquals("addons", vm.remoteDestination.value)
        vm.openShortcut("favorites", FormFactor.TV)
        assertEquals(HomeFocus.FAVORITES, vm.homeFocus.value)
        assertEquals("na TV o destino aberto fica", "addons", vm.remoteDestination.value)
    }

    @Test
    fun searchFiltersByQualityAndRemembersTheTerm() {
        val vm = connected()
        vm.watch(vm.searchResults)
        vm.setQuery("canal um")
        awaitMain("resultado") { vm.searchResults.value.groups.map { it.display_name } == listOf("Canal Um") }
        vm.setQualityFilter("4K")
        awaitMain("nenhum em 4K") { vm.searchResults.value.matches("canal um", "4K") }
        assertTrue(vm.searchResults.value.groups.isEmpty())

        vm.submitSearch()
        assertEquals(listOf("canal um"), vm.searchHistory.value)
        vm.clearSearchHistory()
        assertTrue(vm.searchHistory.value.isEmpty())
        vm.openSearch()
        vm.closeSearch()
        assertEquals("", vm.query.value)
    }

    @Test
    fun searchAlsoAsksTheServerForMoviesAndSeries() {
        answer("/api/vod/movies", """{"ok":true,"available":true,"total":1,"view":"titles","items":[{"id":"m","title":"Filme"}]}""")
        answers["/api/vod/series"] = { status(503) }
        val vm = connected()
        vm.watch(vm.cinemaMatches)
        vm.setQuery("filme")
        awaitMain("filmes") { vm.cinemaMatches.value.toString().contains("Filme") }
        val requests = count("/api/vod/movies")
        vm.retryCinemaSearch()
        awaitMain("nova tentativa") { count("/api/vod/movies") > requests || count("/api/vod/series") > 1 }
    }

    @Test
    fun homeRailsAreComputedOncePerCatalog() {
        val vm = connected()
        val snap = vm.snapshot.value!!
        val rails = vm.homeRails(snap)
        assertEquals(setOf("news"), rails.keys)
        assertSame(rails, vm.homeRails(snap))
        assertTrue(vm.heroItems(snap).isEmpty())
        val featured = snap.copy(groupsByCategory = snap.groupsByCategory + ("destaque" to snap.groupsByCategory.getValue("news").take(1)))
        assertEquals(listOf("Canal Um"), vm.heroItems(featured).map { it.display_name })
        assertEquals(listOf("Canal Dois"), vm.homeRails(featured).getValue("news").map { it.display_name })
    }

    // ---- Reprodução ----------------------------------------------------------

    @Test
    fun aChannelSkipsReportedSourcesAndKeepsOneHistoryEntry() {
        val vm = connected()
        val channel = group("g", variant("g1"), variant("g2"))
        vm.reportBadSource(channel.variants[0].url)
        vm.openDetails(channel)
        vm.playFromDetails(channel)
        assertNull(vm.details.value)
        assertEquals("g2", vm.nowPlaying.value?.variant?.id)

        vm.retryPlayer()
        assertEquals(1L, vm.nowPlaying.value?.reloadToken)
        vm.playVariant(channel, channel.variants[0].url)
        assertEquals("g1" to 0L, vm.nowPlaying.value?.let { it.variant.id to it.reloadToken })
        vm.playVariant(channel, "https://fixture.invalid/sumiu")
        assertEquals("fonte que saiu da lista: vale a principal", "g1", vm.nowPlaying.value?.variant?.id)
        assertEquals(listOf("g1", "g2"), vm.history.value.map { it.id })

        vm.setUpNext(UpNext("g", "Próximo") {})
        vm.closePlayer()
        assertNull(vm.nowPlaying.value)
        assertNull(vm.upNext.value)
        vm.retryPlayer()
        assertNull("sem player aberto não há o que repetir", vm.nowPlaying.value)
    }

    @Test
    fun aMovieStartsAtOnceAndGainsTheServerSourcesAsReserve() {
        val vm = connected()
        val movie = group("vod:m", variant("m1", "https://fixture.invalid/m1.mp4"))
        answers["/api/vod/sources"] = { request ->
            ok(titleSources("https://fixture.invalid/m1.mp4", "https://fixture.invalid/reserva.mp4").also { assertEquals("id=m", request.query) })
        }
        vm.play(movie)
        assertEquals("abre sem esperar a rede", "m1", vm.nowPlaying.value?.variant?.id)
        awaitMain("reservas") { vm.nowPlaying.value!!.group.variants.size == 2 }
        assertEquals("https://fixture.invalid/m1.mp4", vm.nowPlaying.value!!.group.primary.url)
        assertEquals(listOf("vod:m"), vm.history.value.map { it.id })

        // Servidor sem a rota: a fonte salva continua tocando.
        answers["/api/vod/sources"] = { status(503) }
        val requests = count("/api/vod/sources")
        vm.play(movie)
        awaitMain("consulta recusada") { count("/api/vod/sources") > requests }
        assertEquals(1, vm.nowPlaying.value!!.group.variants.size)
    }

    @Test
    fun aMovieWhoseSavedSourceFailedWaitsForTheCurrentList() {
        val vm = connected()
        val movie = group("vod:m", variant("m1", "https://fixture.invalid/m1.mp4"))
        VodSourceHistory(app).failed(movie.key, movie.primary.url, online = true)
        answer("/api/vod/sources", titleSources("https://fixture.invalid/reserva.mp4"))
        vm.play(movie)
        assertNull("a fonte que falhou não abre antes da lista", vm.nowPlaying.value)
        awaitMain("fonte nova") { vm.nowPlaying.value != null }
        assertEquals("https://fixture.invalid/reserva.mp4", vm.nowPlaying.value?.variant?.url)
    }

    @Test
    fun anotherAddonSourceReplacesTheSameTitleInTheHistory() {
        val vm = connected()
        val title = group(ADDON_ID_PREFIX + "movie:tt1", variant("a1"), variant("a2"))
        vm.play(title)
        vm.playVariant(title, title.variants[1].url)
        assertEquals(1, vm.history.value.size)
        assertEquals(title.variants[1].url, vm.history.value.single().url)
    }

    private companion object {
        const val MANIFEST = "/api/catalog-v2/manifest"
        val TOKEN = "swd_" + "a".repeat(43)
    }
}
