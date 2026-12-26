package com.streamworks.android.ui

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.os.SystemClock
import android.util.Log
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Custo da cor de fundo por cartão, no aparelho (UX-03). O valor sai no logcat, tag `LogoPalette`. */
class LogoPaletteCostTest {
    private fun logo(side: Int, hue: Int) = Bitmap.createBitmap(side, side, Bitmap.Config.ARGB_8888).also { bitmap ->
        val paint = Paint().apply { color = Color.HSVToColor(floatArrayOf(hue.toFloat(), .8f, .9f)) }
        Canvas(bitmap).drawCircle(side / 2f, side / 2f, side / 3f, paint)
    }

    @Test
    fun paletteFitsInOneFrameAndIsFreeFromCache() {
        val fresh = LongArray(60)
        val cached = LongArray(60)
        for (i in fresh.indices) {
            val bitmap = logo(256, i * 6)
            var start = SystemClock.elapsedRealtimeNanos()
            assertNotNull(paletteFor("test://logo/$i", bitmap))
            fresh[i] = SystemClock.elapsedRealtimeNanos() - start
            start = SystemClock.elapsedRealtimeNanos()
            paletteFor("test://logo/$i", bitmap)
            cached[i] = SystemClock.elapsedRealtimeNanos() - start
            bitmap.recycle()
        }
        fresh.sort()
        cached.sort()
        // Aviso: a ROM da caixa de referência descarta o nível I.
        Log.w("LogoPalette", "novo p50=${fresh[30] / 1000}us p90=${fresh[54] / 1000}us; em cache p50=${cached[30] / 1000}us")
        assertTrue("mediana de ${fresh[30] / 1000} us", fresh[30] < 16_000_000)
        assertTrue("em cache: ${cached[30] / 1000} us", cached[30] < 1_000_000)
    }
}
