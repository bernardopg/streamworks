package com.streamworks.android.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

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
        assertEquals(second, store.bearerToken("http://dois.invalid"))
        store.clear().getOrThrow()
        assertEquals("", store.bearerToken("http://dois.invalid"))
    }

    @Test
    fun tokenFromAnOlderVersionStillWorks() = runBlocking {
        store.save(first).getOrThrow()
        assertEquals(first, store.bearerToken("http://um.invalid"))
    }
}
