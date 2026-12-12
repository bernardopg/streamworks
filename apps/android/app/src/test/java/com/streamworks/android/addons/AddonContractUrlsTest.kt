package com.streamworks.android.addons

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** Mesmas URLs e leituras de `src/addon_contract.py` (normalize_base_url, resource_url, parse_*). */
class AddonContractUrlsTest {
    @Test
    fun baseUrlIsNormalizedLikeTheServer() {
        assertEquals("https://addon.exemplo.invalid/cfg", AddonContract.normalizeBaseUrl(" https://ADDON.exemplo.invalid:443/cfg/manifest.json "))
        assertEquals("https://addon.exemplo.invalid:8443", AddonContract.normalizeBaseUrl("stremio://addon.exemplo.invalid:8443/manifest.json"))
        assertEquals("http://[fd00::1]:7000/a", AddonContract.normalizeBaseUrl("http://[fd00::1]:7000/a/"))
        for (bad in listOf("", "nada", "https://u:p@x.invalid/", "https://x.invalid/?a=1", "https://x.invalid/a b", "https://x.invalid/\u0001")) {
            try { AddonContract.normalizeBaseUrl(bad); fail(bad) } catch (_: AddonContractException) {}
        }
    }

    @Test
    fun resourceUrlQuotesTheIdAndKeepsOnlyKnownExtras() {
        val base = "https://addon.exemplo.invalid"
        assertEquals("$base/stream/series/tt1:1:2.json", AddonContract.resourceUrl(base, "stream", "series", "tt1:1:2"))
        assertEquals(
            "$base/catalog/movie/top/search=a%20b%26c.json",
            AddonContract.resourceUrl(base, "catalog", "movie", "top", mapOf("search" to "a b&c", "outro" to "x", "genre" to "")),
        )
        assertEquals("$base/meta/movie/sx%201.json", AddonContract.resourceUrl(base, "meta", "movie", "sx 1"))
        for ((resource, type, id) in listOf(Triple("x", "movie", "a"), Triple("meta", "radio", "a"), Triple("meta", "movie", ""))) {
            try { AddonContract.resourceUrl(base, resource, type, id); fail() } catch (_: AddonContractException) {}
        }
        assertEquals("$base/configure", AddonContract.configureUrl(base))
    }

    @Test
    fun catalogMetaAndSupportsReadWhatTheServerReads() {
        val items = AddonContract.parseCatalog(
            """{"metas":[{"id":"sx:1","type":"movie","name":"Um","poster":"http://inseguro/p.jpg","genres":["Drama"],"imdbRating":7.5},
               {"id":"sx:1","type":"movie","name":"Repetido"},{"id":"sx:2","type":"radio","name":"x"},{"id":"","type":"movie","name":"y"},"lixo"]}""",
        )
        assertEquals(listOf("Um"), items.map { it.name })
        // ADD-17: capa `http` passa (painel de IPTV); o que não é URL, não.
        assertEquals("http://inseguro/p.jpg", items[0].poster)
        assertTrue(AddonContract.parseCatalog("""{"metas":"não"}""").isEmpty())
        assertNull(AddonContract.parseMeta("""{"meta":null}"""))
        val meta = AddonContract.parseMeta("""{"meta":{"id":"sx:9","type":"series","name":"S","videos":[{"id":"sx:9:1:1","name":"Piloto","season":1,"episode":1},{"id":"sx:9:1:1"},{"id":"sx:9:1:2","season":-1},"x"]}}""")!!
        assertEquals(listOf("Piloto", ""), meta.videos.map { it.title })
        assertNull(meta.videos[1].season)
        val manifest = AddonContract.parseManifest(
            """{"id":"org.x","version":"1.0.0","name":"X","types":["movie"],"resources":["catalog",{"name":"stream","types":["series"],"idPrefixes":["tt"]}],"catalogs":[],"idPrefixes":["sx"]}""",
        )
        assertTrue(AddonContract.supports(manifest, "stream", "series", "tt1"))
        assertFalse(AddonContract.supports(manifest, "stream", "movie", "tt1"))
        assertFalse(AddonContract.supports(manifest, "stream", "series", "sx1"))
        // Prefixo do manifesto vale para recurso sem prefixo próprio, como no servidor.
        assertFalse(AddonContract.supports(manifest, "catalog", "movie", "qualquer"))
        assertTrue(AddonContract.supports(manifest, "catalog", "movie", "sx1"))
        assertFalse(AddonContract.supports(manifest, "meta", "movie", "sx1"))
        assertEquals("FHD", AddonContract.streamQuality("Filme 1080p WEB"))
        assertEquals("", AddonContract.streamQuality("sem nada"))
        assertEquals("dual", AddonContract.streamAudio("DUAL áudio"))
        assertEquals("leg", AddonContract.streamAudio("Legendado"))
        assertEquals(1, AddonContract.parseSubtitles("""{"subtitles":[{"id":"1","url":"https://s.exemplo.invalid/a.srt","lang":"por"}]}""").size)
    }
}
