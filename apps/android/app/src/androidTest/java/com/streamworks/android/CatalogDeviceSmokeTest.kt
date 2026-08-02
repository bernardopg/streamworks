package com.streamworks.android

import android.content.Context
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.data.CatalogCredentialStore
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class CatalogDeviceSmokeTest {
    @Test
    fun credentialIsEncryptedAndSurvivesActivityRecreation() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val token = "device-smoke-token-with-enough-entropy-123456"
        val store = CatalogCredentialStore(context)
        store.clear()
        assertTrue(store.save(token).isSuccess)
        assertTrue(store.configured.value)

        val preferencesDir = context.applicationInfo.dataDir.let { java.io.File(it, "shared_prefs") }
        val rawPreferences = preferencesDir.listFiles().orEmpty().joinToString("\n") {
            runCatching { it.readText() }.getOrDefault("")
        }
        assertFalse("segredo apareceu em SharedPreferences", rawPreferences.contains(token))

        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.recreate()
            scenario.onActivity { activity -> assertFalse(activity.isFinishing) }
        }
        assertTrue(CatalogCredentialStore(context).configured.value)
        assertTrue(store.clear().isSuccess)
    }
}
