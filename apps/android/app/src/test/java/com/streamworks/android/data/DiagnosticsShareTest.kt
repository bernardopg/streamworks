package com.streamworks.android.data

import android.content.ComponentName
import android.content.Intent
import android.content.IntentFilter
import android.os.Looper
import androidx.test.core.app.ApplicationProvider
import java.io.File
import java.util.zip.ZipFile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.shadows.ShadowToast

@RunWith(RobolectricTestRunner::class)
class DiagnosticsShareTest {
    private val app = ApplicationProvider.getApplicationContext<android.app.Application>()
    private val pickup get() = File(app.getExternalFilesDir(null), "diagnostico")

    private fun share() {
        DiagnosticsShare.share(app)
        shadowOf(Looper.getMainLooper()).idle()
    }

    @Test fun withoutAReceiverTheZipIsLeftWhereAComputerCanReadIt() {
        share()
        assertNull("o seletor vazio não pode abrir", shadowOf(app).nextStartedActivity)
        val kept = pickup.listFiles().orEmpty().single()
        ZipFile(kept).use { zip -> assertTrue(zip.getEntry("summary.txt") != null) }
        assertTrue(ShadowToast.getTextOfLatestToast().endsWith("/files/diagnostico"))
    }

    @Test fun onlyTheLatestZipIsKept() {
        pickup.mkdirs()
        File(pickup, "streamworks-diagnostics-antigo.zip").writeText("velho")
        share()
        assertTrue(pickup.listFiles().orEmpty().single().name != "streamworks-diagnostics-antigo.zip")
    }

    @Test fun withAReceiverTheChooserOpens() {
        val receiver = ComponentName("com.exemplo.correio", "com.exemplo.correio.Enviar")
        shadowOf(app.packageManager).apply {
            addActivityIfNotPresent(receiver)
            addIntentFilterForActivity(
                receiver,
                IntentFilter(Intent.ACTION_SEND).apply {
                    addCategory(Intent.CATEGORY_DEFAULT)
                    addDataType("application/zip")
                },
            )
        }
        share()
        assertEquals(Intent.ACTION_CHOOSER, shadowOf(app).nextStartedActivity.action)
        assertTrue(pickup.listFiles().isNullOrEmpty())
    }

    @Test fun aFailedExportTellsTheUser() {
        // Um arquivo no lugar da pasta impede criar o ZIP.
        File(app.filesDir, "diagnostics").apply { deleteRecursively(); mkdirs() }
        File(app.filesDir, "diagnostics/exports").writeText("ocupado")
        share()
        assertNull(shadowOf(app).nextStartedActivity)
        assertEquals("Não foi possível gerar o diagnóstico.", ShadowToast.getTextOfLatestToast())
    }
}
