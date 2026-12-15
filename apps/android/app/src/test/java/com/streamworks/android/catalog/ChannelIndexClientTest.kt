package com.streamworks.android.catalog

import com.streamworks.android.ui.SourceChoice
import com.streamworks.android.ui.firstSourceToPlay
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import mockwebserver3.SocketEffect
import okhttp3.OkHttpClient
import okio.Buffer
import okio.GzipSink
import okio.buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.io.IOException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.security.cert.CertificateException
import java.util.Locale
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLHandshakeException

/**
 * CAT-02: o cliente do índice único contra um servidor HTTP local, com dados
 * sintéticos. Cobre path e query exatos, paginação, facetas, ETag/304, o
 * critério de capacidade (índice ou catálogo móvel), credencial recusada,
 * redirecionamento, corpo inválido ou grande demais, prazo e cancelamento, e
 * a conversão dos cards para os modelos que a tela já usa.
 *
 * Os arquivos de `channel-index/` são as respostas do servidor Python para um
 * índice sintético; `tests/test_android_index_fixtures.py` os mantém iguais ao
 * que as rotas respondem.
 */
class ChannelIndexClientTest {
    private lateinit var server: MockWebServer
    private var token = "token-sintetico"
    private val run = "run-1"

    /** Folga dos testes de prazo: o que se afirma é "não esperou o servidor", não um tempo exato. */
    private val promptlyMs = 15_000L

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.close()
    }

    private fun client(
        base: String = server.url("/").toString().trimEnd('/'),
        pageMaxBytes: Int = ChannelIndexClient.PAGE_MAX_BYTES,
        readTimeoutMs: Long = PublishedCatalogClient.READ_TIMEOUT_MS,
        totalDeadlineMs: Long = ChannelIndexClient.TOTAL_DEADLINE_MS,
        categoriesMaxBytes: Int = ChannelIndexClient.CATEGORIES_MAX_BYTES,
        brandsMaxBytes: Int = ChannelIndexClient.BRANDS_MAX_BYTES,
    ) = ChannelIndexClient(
        httpClient = OkHttpClient(),
        baseUrl = { base },
        bearerToken = { token },
        readTimeoutMs = readTimeoutMs,
        totalDeadlineMs = totalDeadlineMs,
        categoriesMaxBytes = categoriesMaxBytes,
        pageMaxBytes = pageMaxBytes,
        brandsMaxBytes = brandsMaxBytes,
    )

    private fun ok(body: String, vararg headers: Pair<String, String>): MockResponse =
        MockResponse.Builder().code(200).body(body).apply {
            headers.forEach { (name, value) -> addHeader(name, value) }
        }.build()

    private fun status(code: Int, body: String = """{"ok":false}""") =
        MockResponse.Builder().code(code).body(body).build()

    private fun fixture(name: String): String =
        checkNotNull(javaClass.classLoader!!.getResourceAsStream("channel-index/$name.json")) { "sem arquivo $name" }
            .use { it.readBytes().toString(Charsets.UTF_8) }

    /** Query do pedido, na ordem em que foi enviada e já decodificada. */
    private fun query(request: RecordedRequest): List<Pair<String, String?>> =
        (0 until request.url.querySize).map { request.url.queryParameterName(it) to request.url.queryParameterValue(it) }

    private fun variant(
        id: String,
        country: String = "BR",
        quality: String = "HD",
        health: String = "ok",
        format: String = "HLS",
        url: String = "https://stream.example.test/$id.m3u8",
        headers: String = "\"\"",
        label: String = "lista-exemplo",
    ) = """{"id":"$id","title":"Canal Exemplo $quality","url":"$url","headers":$headers,"logo":"",""" +
        """"source":"lista-exemplo","tvg_id":"exemplo.$country","label":"$label","country":"$country",""" +
        """"quality":"$quality","format":"$format","health":"$health","reason":"","group":"Esportes",""" +
        """"genre":"esportes","logo_candidates":[],"catalog":{"country":"${country.lowercase()}"}}"""

    private fun group(key: String, vararg variants: String, country: String = "BR") =
        """{"key":"$key","display_name":"Canal $key","brand":"Exemplo","sports":["futebol"],""" +
            """"logo":"https://logo.example.test/$key.png","logo_candidates":[],"group":"Esportes",""" +
            """"genre":"esportes","adult":false,"country":"$country","countries":["BR","PT"],""" +
            """"quality":"FHD","qualities":["FHD","HD"],"formats":["HLS","TS"],"health":"ok",""" +
            """"variant_count":${variants.size},"catalog":{},"categories":["esportes"],""" +
            (variants.firstOrNull()?.let { """"primary":$it,""" } ?: "") +
            """"variants":[${variants.joinToString(",")}]}"""

    private val facets =
        """{"genre":[{"value":"esportes","label":"Esportes","count":5}],""" +
            """"country":[{"value":"BR","label":"BR","count":4},{"value":"","label":"","count":1}],""" +
            """"health":[{"value":"ok","label":"Funcionando","count":5}],""" +
            """"adult":[{"value":"0","label":"Livre","count":5}]}"""

    private fun page(
        groups: List<String>,
        total: Int,
        offset: Int,
        limit: Int = 40,
        runId: String = run,
        source: String? = "channel_index",
        withFacets: Boolean = offset == 0,
    ) = """{"ok":true,"run_id":"$runId","total":$total,"offset":$offset,"limit":$limit,""" +
        """"groups":[${groups.joinToString(",")}]""" +
        (source?.let { ""","source":"$it"""" } ?: "") +
        (if (withFacets) ""","facets":$facets,"countries":[{"country":"BR","count":4}]""" else "") +
        "}"

    private fun emptyPage(offset: Int = 0) = page(emptyList(), total = 0, offset = offset)

    private fun categories(source: String? = "channel_index") =
        """{"ok":true,"run_id":"$run","categories":[{"slug":"destaque","title":"Em Destaque","count":24},""" +
            """{"slug":"esportes","title":"Esportes","count":5},{"slug":"todos","title":"Todos os Canais","count":9}]""" +
            (source?.let { ""","source":"$it"""" } ?: "") + "}"

    private val emptyBrands = """{"ok":true,"category":"","brands":[],"facets":{}}"""

    private fun <T> IndexResult<T>.value(): T = when (this) {
        is IndexResult.Ok -> value
        else -> throw AssertionError("esperava Ok, veio $this")
    }

    private fun IndexResult<*>.error(): IndexError = when (this) {
        is IndexResult.Failure -> error
        else -> throw AssertionError("esperava Failure, veio $this")
    }

    private fun elapsedMs(startedNanos: Long) = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startedNanos)

    // ---- Rotas, credencial e prefixo -------------------------------------

    @Test
    fun categoriesProbeReadsTheIndexAndSendsTheDeviceToken() = runBlocking {
        server.enqueue(ok(categories(), "ETag" to "\"cat-1\""))
        val result = client().categories()
        val request = server.takeRequest()

        assertEquals("GET", request.method)
        assertEquals("/api/categories", request.url.encodedPath)
        assertNull(request.url.encodedQuery)
        assertEquals("Bearer token-sintetico", request.headers["Authorization"])
        assertEquals("application/json", request.headers["Accept"])
        assertNull(request.headers["If-None-Match"])

        val value = result.value()
        assertEquals(run, value.runId)
        assertEquals(listOf("destaque", "esportes", "todos"), value.categories.map { it.slug })
        assertEquals(Category("esportes", "Esportes", 5), value.categories[1])
        assertEquals("\"cat-1\"", value.etag)
        assertEquals(IndexCapability.Available(run), indexCapability(result))
    }

    @Test
    fun gatewayPrefixOfTheSavedEndpointIsKeptOnTheThreeRoutes() = runBlocking {
        val base = server.url("/catalog/").toString()
        server.enqueue(ok(categories()))
        server.enqueue(ok(emptyPage()))
        server.enqueue(ok(emptyBrands))
        val client = client(base = base)
        client.categories().value()
        client.channelGroups().value()
        client.categoryBrands().value()

        assertEquals("/catalog/api/categories", server.takeRequest().url.encodedPath)
        assertEquals("/catalog/api/channel-groups", server.takeRequest().url.encodedPath)
        assertEquals("/catalog/api/category-brands", server.takeRequest().url.encodedPath)
    }

    @Test
    fun baseUrlVariantsBuildTheSamePath() = runBlocking {
        val root = server.url("/").toString().trimEnd('/')
        val cases = listOf(
            root to "/api/categories",
            "$root/" to "/api/categories",
            "$root//" to "/api/categories",
            "  $root/  " to "/api/categories",
            "$root/catalog" to "/catalog/api/categories",
            "$root/a/b/catalog/" to "/a/b/catalog/api/categories",
            root.replace("http://", "HTTP://") to "/api/categories",
        )
        for ((base, path) in cases) {
            server.enqueue(ok(categories()))
            client(base = base).categories().value()
            assertEquals("base=$base", path, server.takeRequest().url.encodedPath)
        }
    }

    @Test
    fun standaloneOrMalformedEndpointMakesNoRequest() = runBlocking {
        val root = server.url("/").toString().trimEnd('/')
        val hostPort = root.removePrefix("http://")
        val refused = listOf(
            "",
            "   ",
            "ftp://servidor.example.test",
            "servidor.example.test",
            "//servidor.example.test",
            "file:///etc/hosts",
            "http://",
            "http:// espaço",
            // Credencial na URL vaza em log; query e fragmento se misturam aos filtros.
            "http://usuario:senha@$hostPort/catalog",
            "http://usuario@$hostPort/catalog",
            "$root/catalog?x=1",
            "$root/catalog#frag",
        )
        for (base in refused) {
            assertEquals("base=$base", IndexError.NotConfigured, client(base = base).categories().error())
            assertEquals("base=$base", IndexError.NotConfigured, client(base = base).channelGroups().error())
        }
        assertEquals(0, server.requestCount)
        assertEquals(
            IndexCapability.MobileCatalog(IndexError.NotConfigured, permanent = true),
            indexCapability(IndexResult.Failure(IndexError.NotConfigured)),
        )
        // Fonte da URL que lança também não deixa exceção escapar.
        val throwing = ChannelIndexClient(OkHttpClient(), { error("preferências ilegíveis") }, { "" })
        assertEquals(IndexError.NotConfigured, throwing.categories().error())
    }

    @Test
    fun tokenEdgeCases() = runBlocking {
        token = "  token-com-espacos  "
        server.enqueue(ok(emptyPage()))
        client().channelGroups().value()
        assertEquals("Bearer token-com-espacos", server.takeRequest().headers["Authorization"])

        // Token que não cabe num cabeçalho: credencial recusada, sem pedido.
        for (bad in listOf("tökèn", "a\u0000b", "a\tb", "x".repeat(4097), "tok\r\nX-Injetado: 1", "token\ncom quebra")) {
            token = bad
            assertEquals(IndexError.Unauthorized, client().channelGroups().error())
            assertEquals(IndexCapability.CredentialRefused, indexCapability(client().categories()))
        }
        assertEquals(1, server.requestCount)

        // Cofre que falha ao ler: também sem pedido.
        val throwing = ChannelIndexClient(OkHttpClient(), { server.url("/").toString() }, { error("cofre trancado") })
        assertEquals(IndexError.Unauthorized, throwing.categories().error())
        assertEquals(1, server.requestCount)

        // Sem token (LAN) não vai cabeçalho de autorização.
        for (blank in listOf("", "   ")) {
            token = blank
            server.enqueue(ok(emptyPage()))
            client().channelGroups().value()
            assertNull(server.takeRequest().headers["Authorization"])
        }
    }

    @Test
    fun endpointAndTokenAreReadOffTheCallerThread() = runBlocking {
        val threads = CopyOnWriteArrayList<Thread>()
        val base = server.url("/").toString()
        val client = ChannelIndexClient(
            httpClient = OkHttpClient(),
            baseUrl = { threads += Thread.currentThread(); base },
            bearerToken = { threads += Thread.currentThread(); token },
        )
        server.enqueue(ok(categories()))
        val caller = Thread.currentThread()
        client.categories().value()
        // A URL vem de preferências e o token, do cofre: os dois leem disco.
        assertEquals(2, threads.size)
        assertTrue(threads.none { it === caller })
    }

    // ---- Filtros ----------------------------------------------------------

    @Test
    fun sportsInBrazilWithTheDefaultsSendsTheExactQuery() = runBlocking {
        server.enqueue(ok(page(listOf(group("espn", variant("a"))), total = 1, offset = 0)))
        val filters = IndexFilters(category = "esportes", countries = setOf("br"))
        val result = client().channelGroups(filters).value()
        val request = server.takeRequest()

        assertEquals("/api/channel-groups", request.url.encodedPath)
        // Padrões explícitos: "Funcionando" e "Livre".
        assertEquals(
            listOf(
                "category" to "esportes",
                "country" to "BR",
                "health" to "working",
                "adult" to "0",
                "offset" to "0",
                "limit" to "40",
            ),
            query(request),
        )
        assertEquals(listOf("espn"), result.groups.map { it.group.key })
    }

    @Test
    fun everyFilterUsesTheServerParameterNamesInAStableOrder() {
        val filters = IndexFilters(
            category = "esportes",
            countries = setOf("pt", "BR", IndexFilters.UNKNOWN_COUNTRY),
            genres = setOf("noticias", "esportes"),
            qualities = setOf("hd", "4k"),
            formats = setOf("TS", "HLS"),
            health = IndexHealth.Only(setOf("ok", "falhou")),
            rating = IndexRating.ALL,
            sports = setOf("futebol"),
            brands = setOf("Exemplo"),
            query = "  canal exemplo ",
            sort = IndexSort.COUNTRY,
        )
        assertEquals(
            listOf(
                "category" to "esportes",
                "genre" to "esportes,noticias",
                "country" to "BR,PT,__UNKNOWN__",
                "quality" to "4K,HD",
                "format" to "HLS,TS",
                "health" to "falhou,ok",
                "adult" to "all",
                "sport" to "futebol",
                "brand" to "Exemplo",
                "q" to "canal exemplo",
                "sort" to "country",
            ),
            filters.toQuery(),
        )
        assertNull(filters.invalidParameter())
        // O mesmo filtro escrito em outra ordem gera a mesma query (mesmo ETag).
        assertEquals(filters.toQuery(), filters.copy(countries = setOf("__unknown__", "br", " PT ")).toQuery())
        // Sem nenhum filtro só vão os padrões; categoria e busca em branco não vão.
        assertEquals(listOf("health" to "working", "adult" to "0"), IndexFilters().toQuery())
        assertEquals(listOf("health" to "working", "adult" to "0"), IndexFilters(category = "  ", query = " \t").toQuery())
        assertEquals(
            listOf("health" to "all", "adult" to "1"),
            IndexFilters(health = IndexHealth.All, rating = IndexRating.ADULT_ONLY).toQuery(),
        )
        // "Só estas" sem nenhuma não pode cair no padrão do servidor.
        assertEquals("all", IndexFilters(health = IndexHealth.Only(emptySet())).toQuery().toMap()["health"])
        assertEquals("all", IndexFilters(health = IndexHealth.Only(setOf(" "))).toQuery().toMap()["health"])
    }

    @Test
    fun emptyCountryOfTheFacetMeansChannelsWithoutCountry() = runBlocking {
        // A faceta `country` devolve "" para "sem país"; o servidor espera o marcador.
        assertEquals("__UNKNOWN__", IndexFilters(countries = setOf("")).toQuery().toMap()["country"])
        assertEquals("BR,__UNKNOWN__", IndexFilters(countries = setOf("", "br", "  ")).toQuery().toMap()["country"])

        server.enqueue(ok(fixture("groups-unknown-country")))
        val page = client().channelGroups(IndexFilters(countries = setOf(""))).value()
        // A mesma query com que o arquivo foi gravado no servidor.
        assertEquals("country=__UNKNOWN__&health=working&adult=0&offset=0&limit=40", server.takeRequest().url.encodedQuery)
        assertEquals(listOf("CANAL EXEMPLO", "NOTICIAS 24H"), page.groups.map { it.group.key })
        // A edição pedida vem primeiro e é a principal.
        assertEquals("ex-sem-pais", page.groups.first().group.primary.id)
        assertEquals("", page.groups.first().group.primary.country)
    }

    @Test
    fun valueWithACommaIsATypedErrorWithoutAnyRequest() = runBlocking {
        // A vírgula separa a lista no servidor: o valor viraria dois filtros.
        val cases = mapOf(
            IndexFilters(brands = setOf("Notícias, Ltda")) to "brand",
            IndexFilters(sports = setOf("a,b")) to "sport",
            IndexFilters(genres = setOf("esportes", "a,b")) to "genre",
            IndexFilters(countries = setOf("BR,PT")) to "country",
            IndexFilters(qualities = setOf("HD,SD")) to "quality",
            IndexFilters(formats = setOf("HLS,TS")) to "format",
            IndexFilters(health = IndexHealth.Only(setOf("ok,falhou"))) to "health",
        )
        for ((filters, parameter) in cases) {
            assertEquals(parameter, filters.invalidParameter())
            assertEquals(IndexError.InvalidFilter(parameter), client().channelGroups(filters).error())
        }
        // Nas emissoras, `brand` e `sport` não são enviados e não invalidam o pedido.
        assertEquals(IndexError.InvalidFilter("genre"), client().categoryBrands(IndexFilters(genres = setOf("a,b"))).error())
        assertEquals(0, server.requestCount)
        server.enqueue(ok(emptyBrands))
        client().categoryBrands(IndexFilters(brands = setOf("Notícias, Ltda"))).value()
        assertEquals(1, server.requestCount)
        // Vírgula na busca é texto, não lista.
        assertNull(IndexFilters(query = "canal, exemplo").invalidParameter())
    }

    @Test
    fun specialCharactersAndAccentsArriveIntact() = runBlocking {
        val filters = IndexFilters(
            category = "ação & aventura",
            genres = setOf("séries", "a+b", "c#d", "100%", "x=y", "e&f"),
            sports = setOf("Tênis", "Fórmula 1", "vôlei/praia"),
            brands = setOf("Canal+", "A&E", "Notícias?", "日本 TV"),
            query = "  ñandú+1 & \"aspas\" #1 %25 ç  ",
        )
        server.enqueue(ok(emptyPage()))
        client().channelGroups(filters).value()
        val request = server.takeRequest()
        val sent = query(request).toMap()
        assertEquals("ação & aventura", sent["category"])
        assertEquals("100%,a+b,c#d,e&f,séries,x=y", sent["genre"])
        assertEquals("Fórmula 1,Tênis,vôlei/praia", sent["sport"])
        assertEquals("A&E,Canal+,Notícias?,日本 TV", sent["brand"])
        assertEquals("ñandú+1 & \"aspas\" #1 %25 ç", sent["q"])
        val names = query(request).map { it.first }
        assertEquals(names.distinct(), names)
        // O '+' literal não pode virar espaço no servidor.
        assertTrue(request.url.encodedQuery!!.contains("%2B"))
        assertFalse(request.url.encodedQuery!!.contains("+"))
    }

    @Test
    fun caseOfCountryAndQualityDoesNotDependOnTheDeviceLocale() {
        val before = Locale.getDefault()
        try {
            // No turco, "i".uppercase() com o locale do aparelho vira "İ".
            Locale.setDefault(Locale.forLanguageTag("tr-TR"))
            assertEquals("IT", IndexFilters(countries = setOf("it")).toQuery().toMap()["country"])
            assertEquals("FHD", IndexFilters(qualities = setOf("fhd")).toQuery().toMap()["quality"])
        } finally {
            Locale.setDefault(before)
        }
    }

    @Test
    fun categoryBrandsSendsTheFiltersWithoutPagingBrandSportOrSort() = runBlocking {
        server.enqueue(ok(fixture("brands-esportes"), "ETag" to "\"brands-1\""))
        val filters = IndexFilters(
            category = "esportes",
            countries = setOf("BR"),
            brands = setOf("Exemplo"),
            sports = setOf("Tênis"),
            sort = IndexSort.COUNTRY,
        )
        val result = client().categoryBrands(filters).value()
        val request = server.takeRequest()

        assertEquals("/api/category-brands", request.url.encodedPath)
        // O servidor ignora `brand`, `sport` e `sort` aqui: enviá-los só mudaria o ETag.
        assertEquals(
            listOf("category" to "esportes", "country" to "BR", "health" to "working", "adult" to "0"),
            query(request),
        )
        assertEquals("esportes", result.category)
        assertEquals(
            listOf(IndexBrand("Futebol", 5, "sport"), IndexBrand("Tênis", 3, "sport"), IndexBrand("Exemplo", 8, "brand")),
            result.brands,
        )
        assertEquals(Brand("Exemplo", 8), result.brands[2].toBrand())
        assertEquals(
            setOf("genre", "country", "quality", "format", "health", "adult", "sport", "brand"),
            result.facets.keys,
        )
        assertEquals("\"brands-1\"", result.etag)
    }

    @Test
    fun brandsOfChannelsWithoutCountryComeFilled() = runBlocking {
        // Resposta do servidor para country=__UNKNOWN__ nas emissoras.
        server.enqueue(ok(fixture("brands-unknown-country")))
        val brands = client().categoryBrands(IndexFilters(countries = setOf(IndexFilters.UNKNOWN_COUNTRY))).value()
        assertEquals("country=__UNKNOWN__&health=working&adult=0", server.takeRequest().url.encodedQuery)
        assertEquals(listOf(IndexBrand("Futebol", 1, "sport"), IndexBrand("Exemplo", 1, "brand")), brands.brands)
    }

    // ---- Paginação ---------------------------------------------------------

    @Test
    fun paginationWalksToTheEndWithFacetsOnlyOnTheFirstPage() = runBlocking {
        val keys = listOf("a", "b", "c", "d", "e")
        val seen = CopyOnWriteArrayList<List<Pair<String, String?>>>()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                seen += query(request)
                val offset = request.url.queryParameter("offset")!!.toInt()
                val limit = request.url.queryParameter("limit")!!.toInt()
                val slice = keys.drop(offset).take(limit).map { group(it, variant("$it-1")) }
                return ok(page(slice, total = keys.size, offset = offset, limit = limit))
            }
        }
        val client = client()
        val filters = IndexFilters(category = "esportes")
        val pages = mutableListOf<IndexPage>()
        var offset: Int? = 0
        while (offset != null) {
            val page = client.channelGroups(filters, offset = offset, limit = 2, expectedRunId = pages.firstOrNull()?.runId)
                .value()
            pages += page
            offset = page.nextOffset
        }

        assertEquals(listOf("0", "2", "4"), seen.map { it.toMap()["offset"] })
        assertTrue(seen.all { it.toMap()["limit"] == "2" && it.toMap()["category"] == "esportes" })
        assertEquals(keys, pages.flatMap { page -> page.groups.map { it.group.key } })
        assertEquals(listOf(2, 2, 1), pages.map { it.received })
        assertTrue(pages.all { it.total == 5 && it.runId == run })
        assertEquals(4, pages[0].facets!!.getValue("country").first().count)
        assertNull(pages[1].facets)
        assertNull(pages[2].facets)
        assertNull(pages.last().nextOffset)
    }

    @Test
    fun pagesOfTheServerAreWalkedWithTheQueryTheyWereRecordedWith() = runBlocking {
        server.enqueue(ok(fixture("groups-all-esportes-p0")))
        server.enqueue(ok(fixture("groups-all-esportes-p1")))
        val filters = IndexFilters(category = "esportes", health = IndexHealth.All)
        val first = client().channelGroups(filters, limit = 3).value()
        assertEquals("category=esportes&health=all&adult=0&offset=0&limit=3", server.takeRequest().url.encodedQuery)
        assertEquals("run-sintetico", first.runId)
        assertEquals(8, first.total)
        assertEquals(3, first.received)
        assertEquals(3, first.nextOffset)
        assertEquals(listOf("CANAL EXEMPLO", "ESPORTE 1", "ESPORTE 2"), first.groups.map { it.group.key })
        val facets = first.facets!!
        assertEquals(setOf("genre", "country", "quality", "format", "health", "adult", "sport", "brand"), facets.keys)
        assertEquals(IndexFacetValue("", "", 1), facets.getValue("country").first { it.value.isEmpty() })
        assertEquals(
            IndexFacetValue("descansando", "Descansando no cofre", 7),
            facets.getValue("health").first { it.value == "descansando" },
        )
        assertEquals(listOf("Futebol", "Tênis"), facets.getValue("sport").map { it.value })

        val second = client().channelGroups(filters, offset = 3, limit = 3, expectedRunId = first.runId).value()
        assertEquals("category=esportes&health=all&adult=0&offset=3&limit=3", server.takeRequest().url.encodedQuery)
        assertNull(second.facets)
        assertEquals(6, second.nextOffset)
        assertEquals(3, second.groups.size)

        // Além do fim: o servidor devolve o total e nenhuma lista.
        server.enqueue(ok(fixture("groups-past-the-end")))
        val past = client().channelGroups(offset = 999).value()
        assertEquals(10, past.total)
        assertNull(past.facets)
        assertNull(past.nextOffset)
    }

    @Test
    fun totalsThatDisagreeWithThePageNeverLoop() = runBlocking {
        // Página vazia encerra mesmo com total maior.
        server.enqueue(ok(page(emptyList(), total = 9, offset = 4, withFacets = false)))
        val empty = client().channelGroups(offset = 4).value()
        assertEquals(0, empty.received)
        assertNull(empty.nextOffset)

        // Total menor que o que já veio, e total zero com cards na página.
        server.enqueue(ok(page(listOf(group("a", variant("a-1"))), total = 1, offset = 5, withFacets = false)))
        assertNull(client().channelGroups(offset = 5).value().nextOffset)
        server.enqueue(ok(page(listOf(group("a", variant("a-1"))), total = 0, offset = 0)))
        val zero = client().channelGroups().value()
        assertEquals(1, zero.groups.size)
        assertNull(zero.nextOffset)

        // Sem `total` nem `offset` no corpo: valem zero.
        server.enqueue(ok("""{"ok":true,"run_id":"$run","groups":[${group("a", variant("a-1"))}],"source":"channel_index"}"""))
        val missing = client().channelGroups().value()
        assertEquals(0, missing.total)
        assertNull(missing.nextOffset)

        // O servidor mandou mais cards do que o pedido: a conta segue o que veio.
        val many = (1..7).map { group("c-$it", variant("v-$it")) }
        server.enqueue(ok(page(many, total = 20, offset = 0)))
        val more = client().channelGroups(limit = 2).value()
        assertEquals(7, more.received)
        assertEquals(7, more.nextOffset)
    }

    @Test
    fun pageWhereEveryCardIsDroppedStillAdvances() = runBlocking {
        val dropped = (1..3).map { """{"key":"sem-fonte-$it","variants":[]}""" }
        server.enqueue(ok(page(dropped, total = 10, offset = 0)))
        val page = client().channelGroups(limit = 3).value()
        assertEquals(0, page.groups.size)
        assertEquals(3, page.received)
        assertEquals(3, page.nextOffset)
    }

    @Test
    fun pageSizeIsClampedOnBothEndsAndNegativeOffsetBecomesZero() = runBlocking {
        val max = ChannelIndexClient.MAX_PAGE_SIZE
        assertEquals(100, max)
        for ((asked, sent) in listOf(max + 1 to max, 500 to max, Int.MAX_VALUE to max, 0 to 1, -3 to 1, max to max, 7 to 7)) {
            server.enqueue(ok(emptyPage()))
            val page = client().channelGroups(offset = -5, limit = asked).value()
            val query = query(server.takeRequest()).toMap()
            assertEquals("limit pedido $asked", sent.toString(), query["limit"])
            assertEquals("0", query["offset"])
            assertEquals(sent, page.limit)
        }
    }

    @Test
    fun anotherRunInTheMiddleOfPaginationIsRefused() = runBlocking {
        server.enqueue(ok(page(listOf(group("c", variant("c-1"))), total = 5, offset = 2, runId = "run-2")))
        assertEquals(IndexError.RunChanged("run-2"), client().channelGroups(offset = 2, expectedRunId = run).error())
        // Sem run no corpo, com run esperado: recusa.
        server.enqueue(ok("""{"ok":true,"total":0,"offset":0,"groups":[],"source":"channel_index"}"""))
        assertEquals(IndexError.RunChanged(""), client().channelGroups(expectedRunId = run).error())
        // A vitrine também confere o run.
        server.enqueue(ok(page(emptyList(), total = 0, offset = 0, runId = "run-2", withFacets = false)))
        assertEquals(
            IndexError.RunChanged("run-2"),
            client().channelGroups(IndexFilters(category = "destaque"), expectedRunId = run).error(),
        )
    }

    @Test
    fun blankExpectedRunCountsAsNoExpectation() = runBlocking {
        // A sonda que respondeu 304 dá Available(""): o run ainda não é conhecido.
        for (blank in listOf("", "   ")) {
            server.enqueue(ok(emptyPage()))
            assertEquals(run, client().channelGroups(expectedRunId = blank).value().runId)
        }
    }

    @Test
    fun pageOfAnotherOffsetOrWithNegativeTotalIsInvalid() = runBlocking {
        server.enqueue(ok(page(listOf(group("a", variant("a-1"))), total = 5, offset = 0)))
        assertEquals(IndexError.InvalidBody, client().channelGroups(offset = 2).error())
        // O offset é conferido antes do run.
        server.enqueue(ok(page(emptyList(), total = 5, offset = 3, runId = "run-2")))
        assertEquals(IndexError.InvalidBody, client().channelGroups(offset = 2, expectedRunId = run).error())
        server.enqueue(ok(page(emptyList(), total = -1, offset = 0)))
        assertEquals(IndexError.InvalidBody, client().channelGroups().error())
        server.enqueue(ok("""{"ok":true,"run_id":"$run","total":99999999999,"offset":0,"groups":[],"source":"channel_index"}"""))
        assertEquals(IndexError.InvalidBody, client().channelGroups().error())
    }

    // ---- Busca por chave (favoritos, histórico) ---------------------------

    private fun lookupBody(groups: Map<String, String>, runId: String = run, source: String? = "channel_index") =
        """{"ok":true,"run_id":"$runId","groups":{${groups.entries.joinToString(",") { "\"${it.key}\":${it.value}" }}}""" +
            (source?.let { ""","source":"$it"""" } ?: "") + "}"

    @Test
    fun lookupFindsCardsByCardKeyAndBySourceId() = runBlocking {
        server.enqueue(ok(fixture("lookup")))
        val asked = listOf("CANAL EXEMPLO", " esp-3-b ", "NOTICIAS 24H", "nao-existe", "", "CANAL EXEMPLO")
        val found = client().lookup(asked).value()
        val request = server.takeRequest()

        assertEquals("/api/channel-groups/lookup", request.url.encodedPath)
        assertEquals("Bearer token-sintetico", request.headers["Authorization"])
        // Um parâmetro só, sem repetidas nem vazias, na ordem pedida.
        assertEquals(listOf("keys" to "CANAL EXEMPLO,esp-3-b,NOTICIAS 24H,nao-existe"), query(request))
        assertEquals(1, server.requestCount)

        assertEquals("run-sintetico", found.runId)
        // A que não existe no run não entra no resultado.
        assertEquals(listOf("CANAL EXEMPLO", "esp-3-b", "NOTICIAS 24H"), found.cards.keys.toList())
        val card = found.cards.getValue("CANAL EXEMPLO")
        assertEquals("Canal Exemplo", card.group.display_name)
        // Só as fontes funcionando e com URL, como na grade; a saúde sai pelo id.
        assertEquals(
            listOf("ex-br-fhd", "ex-br-hd", "ex-sem-pais", "ex-br-dup"),
            card.group.variants.map { it.id },
        )
        assertEquals("instavel", card.source("ex-br-hd")!!.health)
        assertNull(card.source("ex-pt-hd"))
        assertEquals("ex-br-fhd", card.group.primary.id)
        // O id de uma fonte que não está funcionando ainda acha o card dela,
        // que vem com as fontes que funcionam.
        val bySource = found.cards.getValue("esp-3-b")
        assertEquals("ESPORTE 3", bySource.group.key)
        assertEquals(listOf("esp-3-a"), bySource.group.variants.map { it.id })
        assertNull(bySource.source("esp-3-b"))
        assertEquals("Notícias & Cia 24h", found.cards.getValue("NOTICIAS 24H").group.display_name)
    }

    @Test
    fun lookupKeyOfAHistoryEntryIsTheOneTheCatalogUses() = runBlocking {
        // O histórico guarda a fonte que tocou: o id dela é o da URL, igual ao
        // do servidor, e a chave do título é a do card.
        val url = "https://stream.example.test/ex-br-fhd.m3u8"
        val id = ChannelGrouping.channelId(url)
        val key = ChannelGrouping.cardKey("Canal Exemplo FHD", "Esportes")
        assertEquals("CANALEXEMPLO", key)
        val card = group(key, variant(id, url = url, quality = "FHD"))
        server.enqueue(ok(lookupBody(mapOf(id to card, key to card))))
        val found = client().lookup(listOf(id, key)).value()
        assertEquals(key, found.cards.getValue(id).group.key)
        assertEquals(url, found.cards.getValue(key).group.primary.url)
        assertEquals("keys=$id%2C$key", server.takeRequest().url.encodedQuery)
    }

    @Test
    fun lookupSendsTheScopeCountryAndReadsTheAskedEditionFirst() = runBlocking {
        server.enqueue(ok(fixture("lookup-country")))
        val found = client().lookup(listOf("CANAL EXEMPLO", "ESPORTE 3"), countries = setOf("")).value()
        // O país vai depois das chaves; vazio é o marcador de "sem país".
        assertEquals(
            listOf("keys" to "CANAL EXEMPLO,ESPORTE 3", "country" to "__UNKNOWN__"),
            query(server.takeRequest()),
        )
        // A edição pedida vem na frente e é a principal.
        val card = found.cards.getValue("CANAL EXEMPLO").group
        assertEquals("ex-sem-pais", card.primary.id)
        assertEquals(listOf("ex-sem-pais", "ex-br-fhd", "ex-br-hd", "ex-br-dup"), card.variants.map { it.id })
        // Canal sem a edição pedida vem como sem o parâmetro.
        assertEquals(listOf("esp-3-a"), found.cards.getValue("ESPORTE 3").group.variants.map { it.id })

        // Vários países, em maiúsculas e ordenados; sem país o parâmetro não vai.
        server.enqueue(ok(lookupBody(emptyMap())))
        client().lookup(listOf("a"), countries = setOf("pt", "br")).value()
        assertEquals("keys=a&country=BR%2CPT", server.takeRequest().url.encodedQuery)
        server.enqueue(ok(lookupBody(emptyMap())))
        client().lookup(listOf("a"), countries = emptySet()).value()
        assertEquals("keys=a", server.takeRequest().url.encodedQuery)
        // País com vírgula não vira dois filtros.
        assertEquals(IndexError.InvalidFilter("country"), client().lookup(listOf("a"), countries = setOf("BR,PT")).error())
    }

    @Test
    fun lookupWithoutKeysMakesNoRequest() = runBlocking {
        val found = client().lookup(listOf("", "  ", "a,b")).value()
        assertEquals(IndexLookup(runId = "", cards = emptyMap()), found)
        assertEquals(0, server.requestCount)
        // Chave com vírgula não é pedida; as outras seguem.
        server.enqueue(ok(lookupBody(emptyMap())))
        client().lookup(listOf("a,b", "c")).value()
        assertEquals(listOf("keys" to "c"), query(server.takeRequest()))
    }

    @Test
    fun lookupSendsBatchesBelowTheServerLimitAndJoinsTheAnswers() = runBlocking {
        val size = ChannelIndexClient.LOOKUP_BATCH_SIZE
        assertEquals(100, size)
        val keys = (1..size * 2 + 5).map { "k$it" }
        val batches = CopyOnWriteArrayList<List<String>>()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val asked = request.url.queryParameter("keys")!!.split(",")
                batches += asked
                // Só as chaves pares existem; uma chave não pedida vem a mais.
                val found = asked.filter { it.drop(1).toInt() % 2 == 0 }.associateWith { group(it, variant("v-$it")) }
                return ok(lookupBody(found + ("intrusa" to group("intrusa", variant("v-x")))))
            }
        }
        val found = client().lookup(keys).value()

        assertEquals(listOf(size, size, 5), batches.map { it.size })
        assertEquals(keys, batches.flatten())
        assertEquals(keys.filter { it.drop(1).toInt() % 2 == 0 }, found.cards.keys.toList())
        assertFalse("intrusa" in found.cards)
        assertEquals(run, found.runId)
    }

    @Test
    fun lookupRefusesAnswersOfTwoRuns() = runBlocking {
        val keys = (1..ChannelIndexClient.LOOKUP_BATCH_SIZE + 1).map { "k$it" }
        server.enqueue(ok(lookupBody(mapOf("k1" to group("k1", variant("v-1"))))))
        server.enqueue(ok(lookupBody(emptyMap(), runId = "run-2")))
        assertEquals(IndexError.RunChanged("run-2"), client().lookup(keys).error())
        // O run esperado de quem chama vale desde o primeiro lote; em branco, não.
        server.enqueue(ok(lookupBody(emptyMap(), runId = "run-2")))
        assertEquals(IndexError.RunChanged("run-2"), client().lookup(listOf("k1"), expectedRunId = run).error())
        server.enqueue(ok(lookupBody(emptyMap(), runId = "run-2")))
        assertEquals("run-2", client().lookup(listOf("k1"), expectedRunId = " ").value().runId)
    }

    @Test
    fun lookupFailuresAreTheTypedOnesOfTheOtherRoutes() = runBlocking {
        val keys = listOf("CANAL EXEMPLO")
        // Servidor sem índice: responde pelo catálogo antigo, sem `source`.
        server.enqueue(ok(fixture("legacy-lookup")))
        val legacy = client().lookup(keys).error()
        assertEquals(IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1"), legacy)
        // Gateway anterior à rota: 404 só aqui.
        server.enqueue(status(404))
        assertEquals(IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING), client().lookup(keys).error())
        server.enqueue(status(401))
        assertEquals(IndexError.Unauthorized, client().lookup(keys).error())
        server.enqueue(status(503))
        assertEquals(IndexError.Http(503), client().lookup(keys).error())
        server.enqueue(ok("""{"ok":false}"""))
        assertEquals(IndexError.InvalidBody, client().lookup(keys).error())
        server.enqueue(ok("""{"ok":true,"run_id":"$run","groups":[],"source":"channel_index"}"""))
        assertEquals(IndexError.InvalidBody, client().lookup(keys).error())
        // 304 que ninguém pediu não vira "não modificado".
        server.enqueue(MockResponse.Builder().code(304).build())
        assertEquals(IndexError.InvalidBody, client().lookup(keys).error())
        val body = lookupBody(mapOf("CANAL EXEMPLO" to group("CANAL EXEMPLO", variant("v-1"))))
        server.enqueue(ok(body))
        assertEquals(IndexError.TooLarge, client(pageMaxBytes = body.toByteArray().size - 1).lookup(keys).error())
        assertEquals(IndexError.NotConfigured, client(base = "").lookup(keys).error())

        // Lote que falha no meio derruba a busca inteira.
        val many = (1..ChannelIndexClient.LOOKUP_BATCH_SIZE + 1).map { "k$it" }
        server.enqueue(ok(lookupBody(mapOf("k1" to group("k1", variant("v-1"))))))
        server.enqueue(status(500))
        assertEquals(IndexError.Http(500), client().lookup(many).error())
    }

    @Test
    fun lookupDropsCardsWithNothingToPlay() = runBlocking {
        val cards = mapOf(
            "toca" to group("toca", variant("v-1")),
            "sem-url" to group("sem-url", variant("v-2", url = "")),
        )
        server.enqueue(ok(lookupBody(cards)))
        val found = client().lookup(listOf("toca", "sem-url")).value()
        assertEquals(listOf("toca"), found.cards.keys.toList())
    }

    // ---- Vitrine -----------------------------------------------------------

    @Test
    fun featuredShelfOfTheIndexIsReadAlwaysFromOffsetZero() = runBlocking {
        // Com espaços em volta a categoria é a mesma vitrine.
        for (category in listOf("destaque", " destaque ")) {
            server.enqueue(ok(fixture("groups-featured")))
            val page = client().channelGroups(IndexFilters(category = category), offset = 40).value()
            val sent = query(server.takeRequest()).toMap()
            assertEquals("destaque", sent["category"])
            assertEquals("0", sent["offset"])
            assertEquals(5, page.total)
            assertEquals(5, page.groups.size)
            assertNull(page.facets)
            assertNull(page.nextOffset)
            assertTrue(page.groups.all { card -> card.sources.all { it.working } })
        }
    }

    @Test
    fun featuredShelfOfAServerWithoutIndexIsNotTakenForTheIndex() = runBlocking {
        // Card no formato do servidor sem índice: fontes sem saúde nem formato.
        val legacyCard = """{"key":"EXEMPLO","display_name":"Exemplo","brand":"EXEMPLO","logo":"","group":"Abertos",""" +
            """"quality":"HD","qualities":["HD"],"variant_count":1,"primary":{"id":"g1","title":"Exemplo HD",""" +
            """"url":"https://stream.example.test/g1.m3u8","quality":"HD","source":"lista","label":"HD · lista"},""" +
            """"variants":[{"id":"g1","title":"Exemplo HD","url":"https://stream.example.test/g1.m3u8","quality":"HD",""" +
            """"source":"lista","label":"HD · lista"}]}"""
        val bodies = listOf(
            """{"ok":true,"run_id":"run-antigo","total":1,"offset":0,"limit":40,"countries":[],"groups":[$legacyCard]}""",
            fixture("legacy-groups-featured"),
        )
        for (body in bodies) {
            server.enqueue(ok(body))
            val error = client().channelGroups(IndexFilters(category = "destaque")).error()
            assertEquals(NotOfferedReason.LEGACY_FORMAT, (error as IndexError.NotOffered).reason)
        }
    }

    // ---- ETag --------------------------------------------------------------

    @Test
    fun etagOfThePageIsSentBackAndA304MeansNotModified() = runBlocking {
        server.enqueue(ok(page(listOf(group("a", variant("a-1"))), total = 1, offset = 0), "ETag" to "\"page-1\""))
        server.enqueue(MockResponse.Builder().code(304).build())
        val client = client()
        val first = client.channelGroups().value()
        assertEquals("\"page-1\"", first.etag)
        assertNull(server.takeRequest().headers["If-None-Match"])

        val second = client.channelGroups(ifNoneMatch = first.etag)
        assertEquals(IndexResult.NotModified, second)
        assertEquals("\"page-1\"", server.takeRequest().headers["If-None-Match"])
    }

    @Test
    fun notModifiedOnTheThreeRoutesAndEtagShapes() = runBlocking {
        val client = client()
        val calls = listOf<suspend (String) -> IndexResult<*>>(
            { client.categories(ifNoneMatch = it) },
            { client.channelGroups(ifNoneMatch = it) },
            { client.categoryBrands(ifNoneMatch = it) },
        )
        for (call in calls) {
            server.enqueue(MockResponse.Builder().code(304).addHeader("ETag", "\"e-1\"").build())
            assertEquals(IndexResult.NotModified, call("  W/\"e-1\"  "))
            assertEquals("W/\"e-1\"", server.takeRequest().headers["If-None-Match"])
        }
        // ETag em branco não é enviado; 304 nesse caso não descreve nada.
        server.enqueue(MockResponse.Builder().code(304).build())
        assertEquals(IndexError.InvalidBody, client.categories(ifNoneMatch = "   ").error())
        assertNull(server.takeRequest().headers["If-None-Match"])
        server.enqueue(MockResponse.Builder().code(304).build())
        assertEquals(IndexError.InvalidBody, client.channelGroups().error())
        // 200 sem ETag: etag vazio.
        server.enqueue(ok(emptyPage()))
        assertEquals("", client.channelGroups().value().etag)
        assertEquals(IndexCapability.Available(""), indexCapability(IndexResult.NotModified))
    }

    @Test
    fun etagThatCannotGoInAHeaderIsNeitherKeptNorSent() = runBlocking {
        // O OkHttp aceita ETag não ASCII na resposta, mas lança ao montar o
        // pedido com ele: o cliente o entrega vazio.
        server.enqueue(MockResponse.Builder().code(200).body(emptyPage()).addHeaderLenient("ETag", "\"página-1\"").build())
        assertEquals("", client().channelGroups().value().etag)

        // ETag inválido vindo de quem chama: o pedido sai sem If-None-Match
        // e nenhuma exceção escapa do IndexResult.
        for (bad in listOf("\"página-1\"", "\"e\n-1\"", "\"e\u0000\"", "\"e\t1\"", "x".repeat(600))) {
            server.enqueue(ok(emptyPage()))
            assertEquals(0, client().channelGroups(ifNoneMatch = bad).value().total)
            assertNull(server.takeRequest().headers["If-None-Match"])
        }
        assertEquals("W/\"e-1\"", ChannelIndexClient.sendableEtag("  W/\"e-1\" "))
        assertEquals("", ChannelIndexClient.sendableEtag(null))
    }

    // ---- Redirecionamento --------------------------------------------------

    @Test
    fun redirectToAnotherHostIsNotFollowedAndTheBearerStaysHome() = runBlocking {
        val other = MockWebServer()
        other.start()
        try {
            val target = other.url("/api/categories").toString()
            server.enqueue(MockResponse.Builder().code(302).addHeader("Location", target).build())
            other.enqueue(ok(categories()))
            val result = client().categories()

            assertEquals(IndexError.Http(302), result.error())
            assertEquals("Bearer token-sintetico", server.takeRequest().headers["Authorization"])
            assertEquals(1, server.requestCount)
            // Nenhum pedido, com ou sem token, chega ao outro host.
            assertEquals(0, other.requestCount)
            assertEquals(
                IndexCapability.MobileCatalog(IndexError.Http(302), permanent = false),
                indexCapability(result),
            )
        } finally {
            other.close()
        }
    }

    @Test
    fun redirectOnTheSameHostIsNotFollowedEither() = runBlocking {
        val client = client()
        val calls = listOf<suspend () -> IndexResult<*>>(
            { client.categories() },
            { client.channelGroups() },
            { client.categoryBrands() },
        )
        for ((index, code) in listOf(301, 302, 307).withIndex()) {
            server.enqueue(MockResponse.Builder().code(code).addHeader("Location", "/catalog/api/categories").build())
            assertEquals(IndexError.Http(code), calls[index]().error())
            assertEquals("Bearer token-sintetico", server.takeRequest().headers["Authorization"])
        }
        // 3xx sem Location também é só um status.
        server.enqueue(MockResponse.Builder().code(302).build())
        assertEquals(IndexError.Http(302), client.categories().error())
        // Um pedido por chamada: nenhum segundo pedido para o endereço do Location.
        assertEquals(4, server.requestCount)
    }

    // ---- Capacidade: índice ou catálogo móvel -----------------------------

    @Test
    fun serverOrGatewayWithoutTheRouteFallsBackForGood() = runBlocking {
        val missing = IndexError.NotOffered(NotOfferedReason.ROUTE_MISSING)
        val client = client()
        for (code in listOf(404, 406, 501)) {
            server.enqueue(status(code, "<html>erro $code</html>"))
            val probe = client.categories()
            assertEquals("status $code", missing, probe.error())
            assertEquals(IndexCapability.MobileCatalog(missing, permanent = true), indexCapability(probe))
            server.enqueue(status(code))
            assertEquals(missing, client.channelGroups().error())
            server.enqueue(status(code))
            assertEquals(missing, client.categoryBrands().error())
        }
    }

    @Test
    fun oldFormatFallsBackToTheMobileCatalogButAllowsAnotherProbe() = runBlocking {
        // Servidor sem índice, ou com índice na janela entre publicar o run e
        // regravar o índice: 200 pelo handler antigo, sem `source`.
        server.enqueue(ok(categories(source = null)))
        val probe = client().categories()
        val legacy = IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, runId = run)
        assertEquals(legacy, probe.error())
        assertEquals(IndexCapability.MobileCatalog(legacy, permanent = false), indexCapability(probe))

        // As respostas dos handlers antigos do servidor.
        server.enqueue(ok(fixture("legacy-categories")))
        assertEquals(IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1"), client().categories().error())
        server.enqueue(ok(fixture("legacy-groups-default")))
        assertEquals(IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT, "run-1"), client().channelGroups().error())
        // As emissoras do formato antigo não trazem run.
        server.enqueue(ok(fixture("legacy-brands-esportes")))
        val brands = client().categoryBrands().error()
        assertEquals(IndexError.NotOffered(NotOfferedReason.LEGACY_FORMAT), brands)
        assertEquals(
            IndexCapability.MobileCatalog(brands, permanent = false),
            indexCapability(IndexResult.Failure(brands)),
        )
    }

    @Test
    fun refusedCredentialIsNotAFallback() = runBlocking {
        for (code in listOf(401, 403)) {
            server.enqueue(status(code))
            val probe = client().categories()
            assertEquals(IndexError.Unauthorized, probe.error())
            assertEquals(IndexCapability.CredentialRefused, indexCapability(probe))
        }
        server.enqueue(status(401))
        assertEquals(IndexError.Unauthorized, client().channelGroups().error())
        server.enqueue(status(401))
        assertEquals(IndexError.Unauthorized, client().categoryBrands().error())
    }

    @Test
    fun otherStatusesAreTransientAndAllowAnotherProbe() = runBlocking {
        val client = client()
        for (code in listOf(400, 405, 410, 429, 500, 502, 503, 504)) {
            server.enqueue(status(code, "<html>erro $code</html>"))
            val probe = client.categories()
            assertEquals(IndexError.Http(code), probe.error())
            assertEquals(IndexCapability.MobileCatalog(IndexError.Http(code), permanent = false), indexCapability(probe))
            server.enqueue(status(code))
            assertEquals(IndexError.Http(code), client.channelGroups().error())
            server.enqueue(status(code))
            assertEquals(IndexError.Http(code), client.categoryBrands().error())
        }
        val transient = listOf(
            IndexError.Unreachable,
            IndexError.Tls,
            IndexError.Timeout,
            IndexError.InvalidBody,
            IndexError.TooLarge,
            // Erros da paginação, se chegarem à sonda, não viram "disponível".
            IndexError.RunChanged("x"),
            IndexError.InvalidFilter("brand"),
        )
        for (error in transient) {
            assertEquals(
                IndexCapability.MobileCatalog(error, permanent = false),
                indexCapability(IndexResult.Failure(error)),
            )
        }
    }

    @Test
    fun serverOutOfReachIsUnreachable() = runBlocking {
        val base = server.url("/").toString().trimEnd('/')
        server.close()
        assertEquals(IndexError.Unreachable, client(base = base).categories().error())
    }

    @Test
    fun tlsFailureHasItsOwnError() {
        val errorOf = ChannelIndexClient.Companion::errorOf
        assertEquals(IndexError.Tls, errorOf(SSLHandshakeException("certificado recusado")))
        assertEquals(IndexError.Tls, errorOf(IOException("x", CertificateException("expirado"))))
        assertEquals(IndexError.Unreachable, errorOf(UnknownHostException("servidor.example.test")))
        assertEquals(IndexError.Unreachable, errorOf(SocketTimeoutException("x")))
        assertEquals(IndexError.Unreachable, errorOf(IOException("conexão cortada")))
        assertEquals(IndexError.InvalidBody, errorOf(IllegalArgumentException("x")))
    }

    // ---- Corpo inválido, truncado ou grande demais ------------------------

    @Test
    fun okFalseIsInvalidOnTheThreeRoutes() = runBlocking {
        val refused = """{"ok":false,"error":"índice indisponível"}"""
        val client = client()
        server.enqueue(ok(refused))
        assertEquals(IndexError.InvalidBody, client.categories().error())
        server.enqueue(ok(refused))
        assertEquals(IndexError.InvalidBody, client.channelGroups().error())
        // Sem `facets` e com ok=false: é corpo inválido, não formato antigo.
        server.enqueue(ok(refused))
        assertEquals(IndexError.InvalidBody, client.categoryBrands().error())
        // ok=false não vira formato antigo nem com o resto do corpo no lugar.
        server.enqueue(ok(categories().replace("\"ok\":true", "\"ok\":false")))
        assertEquals(IndexError.InvalidBody, client.categories().error())
        server.enqueue(ok(emptyBrands.replace("\"ok\":true", "\"ok\":false")))
        assertEquals(IndexError.InvalidBody, client.categoryBrands().error())
    }

    @Test
    fun truncatedOrMalformedBodyIsInvalid() = runBlocking {
        val whole = page(listOf(group("a", variant("a-1"))), total = 1, offset = 0)
        val bodies = listOf(
            whole.dropLast(whole.length / 2),
            "<html>não é JSON</html>",
            "",
            "[]",
            "$whole lixo depois",
            """{"ok":true,"run_id":"$run","total":"muitos","offset":0,"groups":[],"source":"channel_index"}""",
        )
        for (body in bodies) {
            server.enqueue(ok(body))
            assertEquals("corpo: $body", IndexError.InvalidBody, client().channelGroups().error())
        }
        for (body in listOf("", "[]", "{}", """{"ok":true,"run_id":"$run","categories":{},"source":"channel_index"}""")) {
            server.enqueue(ok(body))
            assertEquals("corpo: $body", IndexError.InvalidBody, client().categories().error())
        }
        server.enqueue(MockResponse.Builder().code(204).build())
        assertEquals(IndexError.InvalidBody, client().categories().error())
    }

    @Test
    fun oneCardWithAWrongTypeInvalidatesTheWholePage() = runBlocking {
        val good = group("bom", variant("b-1"))
        val wrongs = listOf(
            """{"key":"ruim","adult":"sim","variants":[${variant("r-1")}]}""",
            """{"key":"ruim","sports":"futebol","variants":[${variant("r-1")}]}""",
            """{"key":"ruim","countries":[null],"variants":[${variant("r-1")}]}""",
            """{"key":"ruim","variants":{}}""",
            """{"key":["ruim"],"variants":[]}""",
            "\"texto\"",
        )
        for (wrong in wrongs) {
            server.enqueue(ok(page(listOf(good, wrong), total = 2, offset = 0)))
            assertEquals("card: $wrong", IndexError.InvalidBody, client().channelGroups().error())
        }
    }

    @Test
    fun bodyAboveTheLimitIsRefusedWithAndWithoutContentLength() = runBlocking {
        val body = page((1..20).map { group("canal-$it", variant("v-$it")) }, total = 20, offset = 0)
        val size = body.toByteArray().size

        server.enqueue(ok(body))
        assertEquals(IndexError.TooLarge, client(pageMaxBytes = size - 1).channelGroups().error())

        // Sem Content-Length o corte acontece durante a leitura em stream.
        server.enqueue(MockResponse.Builder().code(200).chunkedBody(body, 256).build())
        assertEquals(IndexError.TooLarge, client(pageMaxBytes = size - 1).channelGroups().error())

        server.enqueue(MockResponse.Builder().code(200).chunkedBody(body, 256).build())
        assertEquals(20, client(pageMaxBytes = size).channelGroups().value().groups.size)

        // Teto provisório de uma página, até a medição na caixa.
        assertEquals(2 * 1024 * 1024, ChannelIndexClient.PAGE_MAX_BYTES)
    }

    @Test
    fun byteLimitsOfTheOtherTwoRoutes() = runBlocking {
        val categories = categories()
        val categoriesSize = categories.toByteArray().size
        server.enqueue(ok(categories))
        assertEquals(IndexError.TooLarge, client(categoriesMaxBytes = categoriesSize - 1).categories().error())
        server.enqueue(MockResponse.Builder().code(200).chunkedBody(categories, 16).build())
        assertEquals(IndexError.TooLarge, client(categoriesMaxBytes = categoriesSize - 1).categories().error())
        server.enqueue(ok(categories))
        assertEquals(3, client(categoriesMaxBytes = categoriesSize).categories().value().categories.size)

        val brands = fixture("brands-esportes")
        val brandsSize = brands.toByteArray().size
        server.enqueue(MockResponse.Builder().code(200).chunkedBody(brands, 64).build())
        assertEquals(IndexError.TooLarge, client(brandsMaxBytes = brandsSize - 1).categoryBrands().error())
        server.enqueue(ok(brands))
        assertEquals(3, client(brandsMaxBytes = brandsSize).categoryBrands().value().brands.size)
    }

    private fun gzip(text: String): Buffer {
        val out = Buffer()
        GzipSink(out).buffer().use { it.writeUtf8(text) }
        return out
    }

    @Test
    fun gzipBodyIsLimitedByTheDecompressedSize() = runBlocking {
        val body = page((1..40).map { group("canal-$it", variant("v-$it")) }, total = 40, offset = 0)
        val size = body.toByteArray().size
        assertTrue("o corpo comprimido precisa ser bem menor", gzip(body).size * 3 < size)

        fun compressed() =
            MockResponse.Builder().code(200).addHeader("Content-Encoding", "gzip").body(gzip(body)).build()

        // Teto entre o tamanho comprimido e o descomprimido: recusa.
        server.enqueue(compressed())
        assertEquals(IndexError.TooLarge, client(pageMaxBytes = size - 1).channelGroups().error())
        assertEquals("gzip", server.takeRequest().headers["Accept-Encoding"])

        server.enqueue(compressed())
        assertEquals(40, client(pageMaxBytes = size).channelGroups().value().groups.size)
    }

    // ---- Prazo e cancelamento ---------------------------------------------

    @Test
    fun silentServerFailsFast() = runBlocking {
        // O servidor nunca responde: sem o prazo de leitura o teste não terminaria.
        server.enqueue(MockResponse.Builder().onResponseStart(SocketEffect.Stall).build())
        val started = System.nanoTime()
        val result = client(readTimeoutMs = 300, totalDeadlineMs = 60_000).channelGroups()
        assertEquals(IndexError.Unreachable, result.error())
        assertTrue(elapsedMs(started) < promptlyMs)
    }

    @Test
    fun totalDeadlineCutsAResponseThatDragsOn() = runBlocking {
        // Um byte por segundo: a leitura nunca estoura, só o teto total corta.
        val body = page(listOf(group("a", variant("a-1"))), total = 1, offset = 0)
        server.enqueue(ok(body).newBuilder().throttleBody(1, 1, TimeUnit.SECONDS).build())
        val started = System.nanoTime()
        val result = client(readTimeoutMs = 60_000, totalDeadlineMs = 400).channelGroups()
        assertEquals(IndexError.Timeout, result.error())
        assertTrue(elapsedMs(started) < promptlyMs)

        // O teto também vale enquanto os cabeçalhos não chegam.
        server.enqueue(MockResponse.Builder().code(200).body("{}").headersDelay(60, TimeUnit.SECONDS).build())
        assertEquals(IndexError.Timeout, client(readTimeoutMs = 60_000, totalDeadlineMs = 400).categories().error())
    }

    @Test
    fun cancellingTheCallerStopsTheRequestInsteadOfReportingAFailure() = runBlocking {
        server.enqueue(MockResponse.Builder().onResponseStart(SocketEffect.Stall).build())
        val client = client(readTimeoutMs = 60_000, totalDeadlineMs = 60_000)
        val pending = async(Dispatchers.IO) { client.channelGroups() }
        // O pedido chegou ao servidor: o cancelamento pega a chamada em curso.
        assertEquals("/api/channel-groups", server.takeRequest(30, TimeUnit.SECONDS)!!.url.encodedPath)
        val started = System.nanoTime()
        pending.cancel()
        try {
            pending.await()
            fail("o cancelamento deveria propagar")
        } catch (expected: CancellationException) {
            // Cancelamento não vira IndexResult.Failure.
        }
        assertTrue(pending.isCancelled)
        // Sem o cancelamento do socket, só os prazos de 60 s encerrariam a espera.
        assertTrue(elapsedMs(started) < promptlyMs)
    }

    @Test
    fun cancellationInTheMiddleOfTheBodyPropagates() = runBlocking {
        val body = page(listOf(group("a", variant("a-1"))), total = 1, offset = 0)
        server.enqueue(ok(body).newBuilder().throttleBody(4, 500, TimeUnit.MILLISECONDS).build())
        val client = client(readTimeoutMs = 60_000, totalDeadlineMs = 60_000)
        val pending = async(Dispatchers.IO) { client.channelGroups() }
        assertNotNull(server.takeRequest(30, TimeUnit.SECONDS))
        delay(700) // cabeçalhos e os primeiros bytes já chegaram
        pending.cancel()
        try {
            pending.await()
            fail("o cancelamento deveria propagar")
        } catch (expected: CancellationException) {
            // ok
        }
        assertTrue(pending.isCancelled)
    }

    @Test
    fun callerTimeoutIsACancellationNotAnIndexTimeout() = runBlocking {
        server.enqueue(MockResponse.Builder().code(200).body("{}").headersDelay(60, TimeUnit.SECONDS).build())
        val client = client(readTimeoutMs = 60_000, totalDeadlineMs = 60_000)
        try {
            withTimeout(300) { client.channelGroups() }
            fail("o prazo de quem chama deveria estourar")
        } catch (expected: TimeoutCancellationException) {
            // O prazo é de quem chama: não vira IndexResult.Failure(Timeout).
        }
    }

    // ---- Conversão para os modelos da tela --------------------------------

    @Test
    fun cardBecomesTheChannelGroupTheScreenAlreadyUses() = runBlocking {
        val body = page(
            listOf(
                group(
                    "CANAL EXEMPLO",
                    variant("br-fhd", country = "BR", quality = "FHD", headers = """{"User-Agent":"Player/1.0","X-Num":7}"""),
                    variant("br-hd", country = "BR", quality = "HD", health = "instavel", format = "TS"),
                    variant("pt-hd", country = "PT", quality = "HD", health = "falhou", label = "lista-exemplo · Falhou"),
                ),
            ),
            total = 1,
            offset = 0,
        )
        server.enqueue(ok(body))
        val card = client().channelGroups(IndexFilters(health = IndexHealth.All)).value().groups.single()
        val group = card.group

        assertEquals("CANAL EXEMPLO", group.key)
        assertEquals("Canal CANAL EXEMPLO", group.display_name)
        assertEquals("Exemplo", group.brand)
        assertEquals("https://logo.example.test/CANAL EXEMPLO.png", group.logo)
        assertEquals("Esportes", group.group)
        assertEquals("FHD", group.quality)
        assertEquals(listOf("FHD", "HD"), group.qualities)
        assertEquals("BR", group.country)
        assertEquals(listOf("BR", "PT"), group.countries)
        assertEquals(3, group.variant_count)
        assertEquals(group.variants.first(), group.primary)

        val first = group.variants[0]
        assertEquals(
            ChannelVariant(
                id = "br-fhd",
                indexHealth = "ok",
                title = "Canal Exemplo FHD",
                url = "https://stream.example.test/br-fhd.m3u8",
                group = "Esportes",
                source = "lista-exemplo",
                quality = "FHD",
                country = "BR",
                tvg_id = "exemplo.BR",
                label = "lista-exemplo",
                // Só cabeçalho de texto entra; o servidor manda "" quando não há.
                headers = mapOf("User-Agent" to "Player/1.0"),
            ),
            first,
        )
        assertEquals(emptyMap<String, String>(), group.variants[1].headers)
        assertEquals("lista-exemplo · Falhou", group.variants[2].label)

        // Dados só do índice: saúde, formato e categoria.
        assertEquals(listOf("ok", "instavel", "falhou"), card.sources.map { it.health })
        assertEquals(listOf("HLS", "TS", "HLS"), card.sources.map { it.format })
        assertEquals(listOf(true, true, false), card.sources.map { it.working })
        assertEquals("esportes", card.genre)
        assertFalse(card.adult)
        assertEquals(listOf("futebol"), card.sports)
        assertEquals(listOf("HLS", "TS"), card.formats)
        assertEquals("ok", card.health)
    }

    @Test
    fun cardOfTheServerFieldByField() = runBlocking {
        server.enqueue(ok(fixture("groups-all-esportes-p0")))
        val card = client().channelGroups(IndexFilters(category = "esportes", health = IndexHealth.All), limit = 3)
            .value().groups.first()
        val group = card.group
        assertEquals("CANAL EXEMPLO", group.key)
        assertEquals("Canal Exemplo", group.display_name)
        assertEquals("Exemplo", group.brand)
        assertEquals("https://logo.example.test/exemplo.png", group.logo)
        assertEquals("Esportes", group.group)
        assertEquals("esportes", card.genre)
        assertEquals("4K", group.quality)
        assertEquals(listOf("4K", "FHD", "HD", "SD"), group.qualities)
        assertEquals("BR", group.country)
        assertEquals(listOf("BR", "", "LATAM", "AR", "PT"), group.countries)
        assertEquals(listOf("DASH", "HLS", "TS"), card.formats)
        assertEquals("ok", card.health)
        assertEquals(listOf("Futebol"), card.sports)
        // Sete fontes na rota; a que não tem URL sai antes de o card ser montado.
        assertEquals(
            listOf("ex-br-fhd", "ex-br-hd", "ex-pt-hd", "ex-sem-pais", "ex-latam-4k", "ex-br-dup"),
            group.variants.map { it.id },
        )
        assertEquals(6, group.variant_count)
        assertEquals(listOf("ok", "instavel", "falhou", "ok", "nao_testado", "ok"), card.sources.map { it.health })
        assertEquals(listOf("HLS", "TS", "HLS", "HLS", "DASH", "HLS"), card.sources.map { it.format })
        // headers: objeto, "" e {} do servidor.
        assertEquals(mapOf("User-Agent" to "Player/1.0"), group.variants[0].headers)
        assertEquals(emptyMap<String, String>(), group.variants[1].headers)
        assertEquals(emptyMap<String, String>(), group.variants[2].headers)
        // Rótulo com a saúde de quem não está funcionando.
        assertEquals("HD · lista-exemplo · Falhou", group.variants[2].label)
        assertEquals("4K · lista-exemplo · Não testado", group.variants[4].label)
        assertEquals("Esportes", group.variants[0].group)
        assertEquals("ex-br-fhd.ex", group.variants[0].tvg_id)
        assertEquals("lista-exemplo", group.variants[0].source)
    }

    @Test
    fun otherAnswersOfTheServerAreRead() = runBlocking {
        server.enqueue(ok(fixture("categories")))
        val tabs = client().categories().value()
        assertEquals("run-sintetico", tabs.runId)
        assertEquals(listOf("destaque", "esportes", "noticias", "filmes", "todos"), tabs.categories.map { it.slug })
        assertEquals(Category("noticias", "Notícias", 1), tabs.categories[2])
        assertEquals(Category("todos", "Todos os Canais", 10), tabs.categories.last())

        // Busca com acento e '&', na query com que o arquivo foi gravado.
        server.enqueue(ok(fixture("groups-search-accent")))
        val search = client().channelGroups(IndexFilters(query = "Notícias & Cia")).value()
        server.takeRequest()
        assertEquals(
            "health=working&adult=0&q=Not%C3%ADcias%20%26%20Cia&offset=0&limit=40",
            server.takeRequest().url.encodedQuery,
        )
        assertEquals("Notícias & Cia 24h", search.groups.single().group.display_name)
        assertEquals("Notícias, Ltda", search.groups.single().group.brand)
    }

    @Test
    fun headersInEveryShapeAServerCanSend() = runBlocking {
        val shapes = listOf(
            "\"\"" to emptyMap(),
            "{}" to emptyMap(),
            "null" to emptyMap(),
            "[]" to emptyMap(),
            "[\"User-Agent\",\"x\"]" to emptyMap(),
            "\"User-Agent: x\"" to emptyMap(),
            "7" to emptyMap(),
            """{"User-Agent":"UA/1","Referer":"https://ref.example.test/"}""" to
                mapOf("User-Agent" to "UA/1", "Referer" to "https://ref.example.test/"),
            """{"A":"1","B":2,"C":null,"D":true,"E":{"x":"y"},"F":["z"]}""" to mapOf("A" to "1"),
        )
        val variants = shapes.mapIndexed { i, (raw, _) -> variant("h-$i", headers = raw) }
        server.enqueue(ok(page(listOf(group("cabecalhos", *variants.toTypedArray())), total = 1, offset = 0)))
        val group = client().channelGroups().value().groups.single().group
        shapes.forEachIndexed { i, (raw, expected) ->
            assertEquals("headers=$raw", expected, group.variants[i].headers)
        }
    }

    @Test
    fun nullAndMissingFieldsFallBackToDefaults() = runBlocking {
        val url = "https://stream.example.test/n.m3u8"
        val nullCard = """{"key":"nulos","display_name":null,"brand":null,"sports":null,"logo":null,"group":null,""" +
            """"genre":null,"adult":null,"country":null,"countries":null,"quality":null,"qualities":null,""" +
            """"formats":null,"health":null,"primary":null,"variants":[{"id":null,"title":null,"url":"$url",""" +
            """"headers":null,"logo":null,"source":null,"tvg_id":null,"label":null,"country":null,"quality":null,""" +
            """"format":null,"health":null,"reason":null,"group":null}]}"""
        val bare = """{"key":"minimo","variants":[{"url":"$url"}]}"""
        server.enqueue(ok(page(listOf(nullCard, bare), total = 2, offset = 0)))
        val page = client().channelGroups().value()
        assertEquals(listOf("nulos", "minimo"), page.groups.map { it.group.key })
        for (card in page.groups) {
            val group = card.group
            assertEquals("", group.display_name)
            assertEquals("", group.brand)
            assertEquals("SD", group.quality)
            assertEquals(emptyList<String>(), group.countries)
            assertEquals(ChannelVariant(id = "", title = "", url = url), group.primary)
            assertFalse(card.adult)
            assertEquals("", card.health)
            // Sem saúde informada a fonte não conta como funcionando.
            assertFalse(card.sources.single().working)
        }
    }

    @Test
    fun sourceWithoutUrlIsDroppedBeforeTheCardIsBuilt() = runBlocking {
        val cards = listOf(
            // A principal do servidor não tem URL: a do card é a primeira que toca.
            group("primeira-vazia", variant("vazia", url = ""), variant("toca", quality = "FHD"), variant("espacos", url = "  ")),
            """{"key":"so-principal","display_name":"Só Principal","brand":"Exemplo",""" +
                """"primary":${variant("p-1", quality = "")},"variants":[]}""",
            """{"key":"principal-vazia","primary":${variant("p-2", url = "")},"variants":[]}""",
            group("sem-url", variant("x-1", url = ""), variant("x-2", url = "")),
            """{"key":"vazio","display_name":"Vazio","brand":"Exemplo","variants":[]}""",
            group("", variant("sem-chave")),
        )
        server.enqueue(ok(page(cards, total = 6, offset = 0)))
        val page = client().channelGroups().value()

        assertEquals(6, page.received)
        assertEquals(listOf("primeira-vazia", "so-principal"), page.groups.map { it.group.key })
        val first = page.groups[0]
        assertEquals("toca", first.group.primary.id)
        assertEquals(listOf("toca"), first.group.variants.map { it.id })
        assertEquals(1, first.group.variant_count)
        assertEquals(listOf("toca"), first.sources.map { it.variant.id })
        assertNull(first.source("vazia"))

        val onlyPrimary = page.groups[1].group
        assertEquals("p-1", onlyPrimary.primary.id)
        assertEquals(listOf("p-1"), onlyPrimary.variants.map { it.id })
        // Qualidade ausente vira o padrão do modelo.
        assertEquals("SD", onlyPrimary.primary.quality)
        // Nenhum card convertido tem principal sem URL.
        assertTrue(page.groups.all { it.group.primary.url.isNotBlank() })
        // A paginação conta o que o servidor mandou, não o que sobrou.
        assertNull(page.nextOffset)
    }

    @Test
    fun cardWithManyEditionsAndQualitiesWorksWithTheSourceSelector() = runBlocking {
        server.enqueue(ok(fixture("groups-all-esportes-p0")))
        val card = client().channelGroups(IndexFilters(category = "esportes", health = IndexHealth.All), limit = 3)
            .value().groups.first()
        val group = card.group

        // Seis fontes com URL; uma repete a URL de outra.
        assertEquals(6, group.variants.size)
        assertEquals(5, SourceChoice.playableCount(group))
        val playable = SourceChoice.playable(group)
        assertEquals(listOf("ex-br-fhd", "ex-br-hd", "ex-pt-hd", "ex-sem-pais", "ex-latam-4k"), playable.map { it.id })
        assertEquals(playable, SourceChoice.sourceRows(group))

        assertEquals(listOf("BR", "", "LATAM", "PT"), SourceChoice.editions(group))
        assertEquals(listOf("FHD", "HD"), SourceChoice.qualities(group, "BR"))
        assertEquals(listOf("4K"), SourceChoice.qualities(group, "LATAM"))
        assertEquals(listOf("SD"), SourceChoice.qualities(group, ""))
        assertEquals("ex-br-hd", SourceChoice.pick(group, "BR", "HD")!!.id)
        assertEquals("ex-pt-hd", SourceChoice.pick(group, "PT", "4K")!!.id)
        assertNull(SourceChoice.pick(group, "AR", "HD"))

        assertEquals("BR", SourceChoice.editionCode(playable[0].country))
        assertNull(SourceChoice.editionCode(playable[3].country))
        assertEquals("LATAM", SourceChoice.editionCode(playable[4].country))
        assertEquals(listOf("BR", "FHD", "Estável", "Fonte 1"), SourceChoice.rowParts(playable, playable[0]))
        assertEquals(listOf("BR", "HD", "Instável", "Fonte 2"), SourceChoice.rowParts(playable, playable[1]))
        assertEquals(listOf("PT", "HD", "Falhou", "Fonte 3"), SourceChoice.rowParts(playable, playable[2]))
        assertEquals(listOf("SD", "Estável", "Fonte 4"), SourceChoice.rowParts(playable, playable[3]))
        assertEquals(listOf("LATAM", "4K", "Sem teste", "Fonte 5"), SourceChoice.rowParts(playable, playable[4]))
        assertEquals("LATAM · 4K · Sem teste · Fonte 5", SourceChoice.rowLabel(playable, playable[4]))
        assertEquals("Brasil · FHD", SourceChoice.label(group, playable[0]))
        assertEquals("América Latina · 4K", SourceChoice.label(group, playable[4]))

        // Queda automática: mesma edição primeiro, depois a lista; nunca em círculo.
        assertEquals("ex-br-hd", SourceChoice.next(group, playable[0].url)!!.id)
        assertEquals("ex-pt-hd", SourceChoice.next(group, playable[1].url)!!.id)
        assertNull(SourceChoice.next(group, playable[4].url))
        assertEquals("ex-br-fhd", firstSourceToPlay(group, emptySet()).id)
        assertEquals("ex-br-hd", firstSourceToPlay(group, setOf(playable[0].url)).id)

        // A tela tira a fonte repetida, então a posição na lista dela não é a
        // do card: saúde e formato de cada linha saem pelo id.
        assertEquals(
            listOf("ok", "instavel", "falhou", "ok", "nao_testado"),
            playable.map { card.source(it)!!.health },
        )
        assertEquals(listOf("HLS", "TS", "HLS", "HLS", "DASH"), playable.map { card.source(it.id)!!.format })
        assertEquals(listOf(true, true, false, true, false), playable.map { card.source(it)!!.working })
        assertEquals(playable[2], card.source("ex-pt-hd")!!.variant)
        assertNull(card.source("ex-ar-vazia"))
        assertNull(card.source("não-existe"))
    }

    @Test
    fun repeatedSourceIdKeepsTheFirstOne() = runBlocking {
        val cards = listOf(group("repetido", variant("mesmo", health = "ok"), variant("mesmo", health = "falhou", url = "https://stream.example.test/outro.m3u8")))
        server.enqueue(ok(page(cards, total = 1, offset = 0)))
        val card = client().channelGroups(IndexFilters(health = IndexHealth.All)).value().groups.single()
        assertEquals(2, card.sources.size)
        assertEquals("ok", card.source("mesmo")!!.health)
    }

    @Test
    fun countryFilterPutsTheAskedEditionFirstEvenWhenItFailed() = runBlocking {
        // Com todas as saúdes e um país pedido, o servidor põe as edições
        // pedidas antes: a principal pode ser uma fonte que falhou.
        val cards = listOf(group("misto", variant("pt-falhou", country = "PT", health = "falhou"), variant("br-ok")))
        server.enqueue(ok(page(cards, total = 1, offset = 0)))
        val card = client().channelGroups(IndexFilters(countries = setOf("PT"), health = IndexHealth.All)).value().groups.single()
        assertEquals("pt-falhou", card.group.primary.id)
        assertFalse(card.source(card.group.primary)!!.working)
        assertEquals("pt-falhou", firstSourceToPlay(card.group, emptySet()).id)
    }
}
