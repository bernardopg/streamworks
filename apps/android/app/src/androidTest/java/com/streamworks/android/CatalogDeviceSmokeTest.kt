package com.streamworks.android

import android.content.Context
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.data.CatalogCredentialStore
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CatalogDeviceSmokeTest {
    @get:Rule val localNetwork = localNetworkGranted()

    @Test
    fun credentialIsEncryptedAndSurvivesActivityRecreation() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val token = "device-smoke-token-with-enough-entropy-123456"
        // Namespace isolado: o teste não apaga nem substitui a credencial do usuário.
        val store = CatalogCredentialStore(context, control = true, scope = "instrumentation")
        try {
            assertTrue(store.save(token).isSuccess)
            assertTrue(store.configured.value)
            val preferencesDir = java.io.File(context.applicationInfo.dataDir, "shared_prefs")
            val rawPreferences = preferencesDir.listFiles().orEmpty().joinToString("\n") {
                runCatching { it.readText() }.getOrDefault("")
            }
            assertFalse("segredo apareceu em SharedPreferences", rawPreferences.contains(token))
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                scenario.recreate()
                scenario.onActivity { activity -> assertFalse(activity.isFinishing) }
            }
            val reloaded = CatalogCredentialStore(context, control = true, scope = "instrumentation")
            reloaded.refresh()
            assertTrue(reloaded.configured.value)
        } finally {
            assertTrue(store.clear().isSuccess)
        }
    }
}
