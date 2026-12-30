package com.streamworks.android.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@Suppress("DEPRECATION")
@RunWith(AndroidJUnit4::class)
class CatalogCredentialStoreTest {
    private val store = CatalogCredentialStore(ApplicationProvider.getApplicationContext<Context>())
    private val first = "swd_" + "a".repeat(43)
    private val second = "swd_" + "b".repeat(43)

    @Test
    fun tokenOnlyGoesToTheServerItWasSavedFor() = runBlocking {
        store.save(first, "http://um.invalid").getOrThrow()
        assertEquals(first, store.bearerToken("http://um.invalid"))
        // A troca grava o token antes do endereço: até lá o servidor anterior não recebe nada.
        store.save(second, "http://dois.invalid").getOrThrow()
        assertEquals("", store.bearerToken("http://um.invalid"))
        store.refresh("http://um.invalid")
        assertFalse("o servidor atual não pode usar esta credencial", store.configured.value)
        assertEquals(second, store.bearerToken("http://dois.invalid"))
        assertEquals(second, store.bearerToken("http://dois.invalid/"))
        store.clear().getOrThrow()
        assertEquals("", store.bearerToken("http://dois.invalid"))
    }

    @Test
    fun aWriteInTheMiddleOfTheReadNeverMixesServers() = runBlocking {
        store.save(first, "http://um.invalid").getOrThrow()
        val writer = launch(Dispatchers.IO) {
            repeat(150) {
                store.save(second, "http://dois.invalid").getOrThrow()
                store.save(first, "http://um.invalid").getOrThrow()
            }
        }
        val seen = mutableSetOf<String>()
        withContext(Dispatchers.Default) { do seen += store.bearerToken("http://um.invalid") while (writer.isActive) }
        // As duas respostas: a leitura caiu mesmo dos dois lados da troca.
        assertEquals(setOf(first, ""), seen)
    }

    @Test
    fun tokenFromAnOlderVersionStillWorksUntilItIsReplaced() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        EncryptedSharedPreferences.create(
            context, "streamworks_catalog_credentials_v1",
            MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        ).edit().putString("catalog_read_token", first).commit()
        store.refresh()
        assertTrue(store.configured.value)
        assertEquals(first, store.bearerToken("http://um.invalid"))
        store.save(second, "http://dois.invalid").getOrThrow()
        assertEquals("", store.bearerToken("http://um.invalid"))
    }
}
