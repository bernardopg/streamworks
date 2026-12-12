package com.streamworks.android

import com.streamworks.android.addons.AddonContract
import com.streamworks.android.data.AddonClearKeyStore
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** ADD-18: chaves ClearKey de fluxo DASH, do contrato até a licença local. Valores sintéticos. */
class AddonClearKeyTest {
    private val kid = "0a".repeat(16)
    private val key = "f5".repeat(16)

    @Test
    fun contractReadsClearKeysLikeTheServer() {
        val stream = AddonContract.parseStream(
            JsonObject(mapOf(
                "url" to JsonPrimitive("https://dash.exemplo.invalid/a.mpd"),
                "behaviorHints" to JsonObject(mapOf("clearKeys" to JsonObject(mapOf(kid.uppercase() to JsonPrimitive(" $key "))))),
            )),
        )!!
        assertEquals(mapOf(kid to key), stream.clearKeys)
        val plain = AddonContract.parseStream(JsonObject(mapOf("url" to JsonPrimitive("https://x.exemplo.invalid/a.m3u8"))))!!
        assertTrue(plain.clearKeys.isEmpty())
        // Um par malformado invalida o conjunto.
        assertTrue(AddonContract.clearKeys(JsonObject(mapOf(kid to JsonPrimitive("curta")))).isEmpty())
        assertTrue(AddonContract.clearKeys(JsonObject(mapOf(kid to JsonPrimitive(key), "x" to JsonPrimitive("y")))).isEmpty())
        assertTrue(AddonContract.clearKeys(JsonObject(mapOf(kid to JsonObject(emptyMap())))).isEmpty())
        assertTrue(AddonContract.clearKeys(JsonObject(emptyMap())).isEmpty())
        assertTrue(AddonContract.clearKeys(JsonPrimitive("texto")).isEmpty())
        val many = (0 until 9).associate { "%032x".format(it) to JsonPrimitive(key) }
        assertTrue(AddonContract.clearKeys(JsonObject(many)).isEmpty())
    }

    @Test
    fun kodiPairBecomesAKeyMap() {
        assertEquals(mapOf(kid to key), AddonContract.parseClearKey("$kid:$key"))
        val other = "11".repeat(16)
        assertEquals(mapOf(kid to key, other to key), AddonContract.parseClearKey("$kid:$key, $other:$key"))
        assertTrue(AddonContract.parseClearKey(kid).isEmpty())
        assertTrue(AddonContract.parseClearKey("$kid:").isEmpty())
        assertTrue(AddonContract.parseClearKey("").isEmpty())
    }

    @Test
    fun licenseIsAJwkSetInBase64Url() {
        val license = AddonClearKeyStore.license(
            mapOf("00112233445566778899aabbccddeeff" to "ffeeddccbbaa99887766554433221100"),
        )
        assertEquals(
            """{"keys":[{"kty":"oct","k":"_-7dzLuqmYh3ZlVEMyIRAA","kid":"ABEiM0RVZneImaq7zN3u_w"}],"type":"temporary"}""",
            license,
        )
        assertEquals("", AddonClearKeyStore.license(emptyMap()))
        assertEquals("", AddonClearKeyStore.license(mapOf(kid to "curta")))
        assertEquals("", AddonClearKeyStore.license(mapOf("zz".repeat(16) to key)))
    }

    @Test
    fun storeKeepsTheLatestKeysAndForgetsOldOnes() {
        val url = "https://dash.exemplo.invalid/store.mpd"
        AddonClearKeyStore.put(url, mapOf(kid to key))
        assertEquals(mapOf(kid to key), AddonClearKeyStore.get(url))
        // Fonte reaberta sem chave: a chave antiga não fica valendo.
        AddonClearKeyStore.put(url, emptyMap())
        assertTrue(AddonClearKeyStore.get(url).isEmpty())
        AddonClearKeyStore.put(url, mapOf(kid to key))
        repeat(70) { AddonClearKeyStore.put("https://dash.exemplo.invalid/outra-$it.mpd", mapOf(kid to key)) }
        assertTrue(AddonClearKeyStore.get(url).isEmpty())
        assertEquals(mapOf(kid to key), AddonClearKeyStore.get("https://dash.exemplo.invalid/outra-69.mpd"))
    }
}
