package com.streamworks.android.ui

import android.graphics.Bitmap
import androidx.core.graphics.scale
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PointMode
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawOutline
import androidx.compose.ui.graphics.lerp
import kotlin.random.Random

/** [darkInk]: logo recortado cuja tinta é escura e some no fundo escuro do app. */
internal data class LogoPalette(val dominant: Int, val secondary: Int, val darkInk: Boolean = false)

private fun luma(color: Int) =
    (299 * (color shr 16 and 255) + 587 * (color shr 8 and 255) + 114 * (color and 255)) / 1000

/** Histograma RGB de 3 bits por componente. Guarda uma amostra real de cada faixa. */
internal fun logoPalette(pixels: IntArray): LogoPalette? {
    val counts = IntArray(512)
    val colors = IntArray(512)
    var clear = 0
    var dark = 0
    var light = 0
    for (pixel in pixels) {
        if (pixel ushr 24 < 128) {
            clear++
            continue
        }
        val luma = luma(pixel)
        if (luma < 56) dark++ else if (luma > 150) light++
        val bin = ((pixel shr 15) and 448) or ((pixel shr 10) and 56) or ((pixel shr 5) and 7)
        counts[bin]++
        colors[bin] = pixel or 0xff000000.toInt()
    }
    val first = counts.indices.maxBy { counts[it] }
    if (counts[first] == 0) return null
    counts[first] = 0
    val second = counts.indices.maxBy { counts[it] }
    val main = colors[first]
    val accent = if (counts[second] > 0) colors[second] else (main and 0xfefefe) ushr 1 or 0xff000000.toInt()
    // Logo com fundo próprio (quase nada transparente) não precisa de contraste.
    return LogoPalette(main, accent, darkInk = clear * 20 > pixels.size && dark > light && dark * 3 > pixels.size - clear)
}

internal class PaletteCache(private val limit: Int) {
    private val values = LinkedHashMap<String, LogoPalette>(16, 0.75f, true)

    @Synchronized operator fun get(url: String) = values[url]
    @Synchronized operator fun set(url: String, colors: LogoPalette) {
        values[url] = colors
        if (values.size > limit) values.remove(values.keys.first())
    }
}

private val palettes = PaletteCache(256)

/** Tom escuro para receber texto e selos claros: quanto mais clara a cor, mais tinta. */
private fun darkTone(color: Int, ink: Float) = lerp(Color(color), SW.Ink, ink + (.9f - ink) * luma(color) / 255f)

internal fun LogoPalette.backdrop() = listOf(darkTone(dominant, .46f), darkTone(secondary, .68f))

/** Fundo do próprio logo. O logo escuro ganha o tom claro da mesma cor. */
internal fun LogoPalette.plate() =
    if (darkInk) listOf(lerp(Color(dominant), Color.White, .88f), lerp(Color(secondary), Color.White, .82f)) else backdrop()

internal fun paletteFor(url: String, bitmap: Bitmap): LogoPalette? {
    return palettes[url] ?: run {
        val width = minOf(bitmap.width, 40)
        val height = minOf(bitmap.height, 40)
        val sample = bitmap.scale(width, height)
        val pixels = IntArray(width * height)
        sample.getPixels(pixels, 0, width, 0, 0, width, height)
        logoPalette(pixels)?.also { palettes[url] = it }
    }
}

/** A chegada da paleta invalida só o desenho. O grão fica parado. */
internal fun Modifier.logoBackground(shape: Shape, low: Boolean, colors: () -> List<Color>) = drawWithCache {
    val outline = shape.createOutline(size, layoutDirection, this)
    val tones = colors()
    if (low) {
        onDrawBehind { drawOutline(outline, tones.first()) }
    } else {
        val brush = Brush.linearGradient(tones)
        val random = Random(13)
        val grain = List(96) {
            Offset(size.width * (.1f + .8f * random.nextFloat()), size.height * (.1f + .8f * random.nextFloat()))
        }
        onDrawBehind {
            drawOutline(outline, brush)
            drawPoints(grain, PointMode.Points, Color.White.copy(alpha = .09f), strokeWidth = density)
        }
    }
}
