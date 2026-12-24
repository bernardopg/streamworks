package com.streamworks.android

import android.content.Context
import android.content.pm.ActivityInfo
import androidx.core.content.edit
import androidx.lifecycle.ViewModelProvider
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.platform.app.InstrumentationRegistry
import com.streamworks.android.data.VodTitle
import com.streamworks.android.player.PlaybackOwner
import com.streamworks.android.player.PlaybackController
import com.streamworks.android.ui.CatalogViewModel
import com.streamworks.android.ui.createPipParams
import com.streamworks.android.ui.toPlaybackGroup
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

class NativeSystemPlaybackTest {
    private fun clickPlaybackAction(label: String) {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val deadline = System.currentTimeMillis() + 5000
        while (System.currentTimeMillis() < deadline) {
            val pending = java.util.ArrayDeque<android.view.accessibility.AccessibilityNodeInfo>()
            // No emulador uma janela do sistema pode virar a "ativa": varre todas.
            automation.serviceInfo = automation.serviceInfo.apply {
                flags = flags or android.accessibilityservice.AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
            }
            automation.windows.mapNotNullTo(pending) { it.root }
            if (pending.isEmpty()) automation.rootInActiveWindow?.let { pending.add(it) }
            var visited = 0
            var controlsShown = false
            while (pending.isNotEmpty() && visited++ < 500) {
                val node = pending.removeFirst()
                if (node.contentDescription?.toString() == "Fechar player") controlsShown = true
                if ((node.text?.toString() == label || node.contentDescription?.toString() == label) &&
                    (node.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK) ||
                        node.parent?.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK) == true)) return
                (0 until node.childCount).forEach { index -> node.getChild(index)?.let { pending.add(it) } }
            }
            // Os controles somem sozinhos durante a reprodução: um toque no vídeo os
            // revela. Tocar com eles visíveis os esconderia (o botão some no buffering).
            if (!controlsShown) {
                // A rotação pode mudar a janela sem atualizar as métricas do contexto.
                val bounds = android.graphics.Rect()
                automation.windows.firstOrNull {
                    it.type == android.view.accessibility.AccessibilityWindowInfo.TYPE_APPLICATION
                }?.getBoundsInScreen(bounds)
                if (!bounds.isEmpty) {
                    val down = android.os.SystemClock.uptimeMillis()
                    for (action in listOf(android.view.MotionEvent.ACTION_DOWN, android.view.MotionEvent.ACTION_UP)) {
                        val event = android.view.MotionEvent.obtain(
                            down, android.os.SystemClock.uptimeMillis(), action,
                            bounds.exactCenterX(), bounds.top + bounds.height() / 3f, 0,
                        )
                        event.source = android.view.InputDevice.SOURCE_TOUCHSCREEN
                        try {
                            check(automation.injectInputEvent(event, true))
                        } finally {
                            event.recycle()
                        }
                    }
                }
            }
            Thread.sleep(650)
        }
        throw AssertionError("controle ausente: $label")
    }

    @Test
    fun mainActivityPlaysInLandscapeAndEntersPip() {
        val base = InstrumentationRegistry.getArguments().getString("fixtureUrl").orEmpty()
        assumeTrue(base.isNotBlank())
        val context = ApplicationProvider.getApplicationContext<Context>()
        val preferences = context.getSharedPreferences("streamworks_user", Context.MODE_PRIVATE)
        val original = preferences.all
        var controller: PlaybackController? = null
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        try {
            ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                scenario.onActivity { activity ->
                    controller = PlaybackOwner.acquireUi(activity)
                    val vm = ViewModelProvider(activity)[CatalogViewModel::class.java]
                    vm.play(VodTitle("system-fixture", "Teste de PiP", "$base/fixture.mp4", headers = mapOf("Referer" to "https://fixture.invalid/")).toPlaybackGroup())
                    activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
                }
                var ready = false
                val deadline = System.currentTimeMillis() + 20000
                while (!ready && System.currentTimeMillis() < deadline) {
                    instrumentation.runOnMainSync {
                        val player = controller?.localPlayer
                        ready = player != null && player.isPlaying && player.videoSize.width == 320
                    }
                    if (!ready) Thread.sleep(100)
                }
                assertTrue("não chegou frame em paisagem", ready)
                scenario.onActivity { controller!!.localPlayer.seekTo(6000) }
                Thread.sleep(500)
                clickPlaybackAction("Pausar")
                Thread.sleep(500)
                instrumentation.runOnMainSync {
                    org.junit.Assert.assertFalse(controller!!.localPlayer.isPlaying)
                    val saved = com.streamworks.android.player.PlaybackProgress(context).read("vod:system-fixture")
                    assertTrue("pausa não gravou retomada: $saved ms", saved in 6100L..9000L)
                }
                clickPlaybackAction("Reproduzir")
                Thread.sleep(500)
                instrumentation.runOnMainSync { assertTrue(controller!!.localPlayer.isPlaying) }
                instrumentation.uiAutomation.takeScreenshot()?.let { image ->
                    java.io.File(context.cacheDir, "landscape-test.png").outputStream().use { image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
                    image.recycle()
                }
                scenario.onActivity { activity ->
                    assertTrue(activity.enterPictureInPictureMode(createPipParams()))
                }
                Thread.sleep(5000)
                scenario.onActivity { activity -> assertTrue("não entrou no PiP", activity.isInPictureInPictureMode) }
                instrumentation.runOnMainSync { assertTrue("PiP interrompeu o stream", controller?.localPlayer?.isPlaying == true) }
                var pipBounds: android.graphics.Rect? = null
                scenario.onActivity { activity ->
                    val location = IntArray(2)
                    val view = activity.window.decorView
                    view.getLocationOnScreen(location)
                    pipBounds = android.graphics.Rect(location[0], location[1], location[0] + view.width, location[1] + view.height)
                }
                instrumentation.uiAutomation.takeScreenshot()?.let { image ->
                    java.io.File(context.cacheDir, "pip-test.png").outputStream().use { image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
                    val rect = pipBounds!!
                    val colored = (1..3).sumOf { x -> (1..3).count { y ->
                        val color = image.getPixel((rect.left + rect.width() * x / 4).coerceIn(0, image.width - 1), (rect.top + rect.height() * y / 4).coerceIn(0, image.height - 1))
                        val channels = listOf(android.graphics.Color.red(color), android.graphics.Color.green(color), android.graphics.Color.blue(color))
                        channels.max() - channels.min() > 20
                    } }
                    image.recycle()
                    assertTrue("janela PiP sem frame colorido: $rect", colored >= 3)
                }
            }
        } finally {
            instrumentation.runOnMainSync {
                controller?.stopAndClear()
                if (controller != null) PlaybackOwner.releaseUi()
            }
            // O fixture não permanece em recentes/favoritos do usuário.
            preferences.edit {
                preferences.all.keys.filterNot { it in original }.forEach { remove(it) }
                original.forEach { (key, value) ->
                    when (value) {
                        is String -> putString(key, value)
                        is Long -> putLong(key, value)
                        is Int -> putInt(key, value)
                        is Float -> putFloat(key, value)
                        is Boolean -> putBoolean(key, value)
                        is Set<*> -> putStringSet(key, value.filterIsInstance<String>().toSet())
                    }
                }
            }
        }
    }
}
