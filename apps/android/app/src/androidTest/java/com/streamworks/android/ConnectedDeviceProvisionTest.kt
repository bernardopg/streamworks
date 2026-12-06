package com.streamworks.android

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.catalog.CatalogRepository
import com.streamworks.android.data.CatalogCredentialStore
import com.streamworks.android.data.ControlRoomEndpoint
import com.streamworks.android.data.RemoteHubClient
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File

/** Provisionamento explícito do próprio aparelho; nenhum segredo em argumentos/logs. */
class ConnectedDeviceProvisionTest {
    @Test
    fun provisionAndVerifyPrivateServer() = runBlocking {
        assumeTrue(InstrumentationRegistry.getArguments().getString("provisionDevice") == "true")
        val context = ApplicationProvider.getApplicationContext<Context>()
        com.streamworks.android.data.DiagnosticsLogger.install(context)
        val input = File(context.cacheDir, "device-provision.json")
        try {
            val config = Json.parseToJsonElement(input.readText()).jsonObject
            val base = config.getValue("base").jsonPrimitive.content
            val catalog = config.getValue("catalog").jsonPrimitive.content
            // Testa o caminho privado pelo Wi-Fi/VPN, não pelo reverse USB. Pelo
            // gateway, Cinema e Estatísticas exigem o mesmo bearer do catálogo.
            val api = RemoteHubClient(base) { catalog }
            assertTrue(api.titles("movies", "", 0).items.any { it.url.isNotBlank() })
            assertTrue(api.titles("series", "", 0).available)
            assertTrue(api.stats().metrics.published_entries > 0)
            // Sem bearer, o gateway recusa: o app nunca lê VOD aberto pela internet.
            assertTrue(runCatching { RemoteHubClient(base).titles("movies", "", 0) }.isFailure)
            assertTrue(CatalogCredentialStore(context).save(catalog).isSuccess)
            assertTrue(ControlRoomEndpoint(context).save(base, allowCleartext = false).isSuccess)
            val repo = CatalogRepository(context)
            repo.loadCached()
            repo.sync()
            assertTrue("catálogo publicado não foi sincronizado", repo.snapshot.value?.origin == "published")
        } finally {
            input.delete()
        }
    }
}
