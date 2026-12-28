package com.streamworks.android.ui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.toArgb
import org.junit.Assert.assertEquals
import org.junit.Test
import kotlin.math.roundToInt

class ThemeContrastTest {
    @Test
    fun textContrastMeetsAAExceptForDocumentedPairs() {
        val gaps = mutableMapOf<String, Int>()
        fun check(name: String, text: Color, background: Color, large: Boolean = false) {
            val fg = text.compositeOver(background).luminance()
            val bg = background.luminance()
            val ratio = (maxOf(fg, bg) + 0.05f) / (minOf(fg, bg) + 0.05f)
            if (ratio < (if (large) 3f else 4.5f)) gaps[name] = (ratio * 100).roundToInt()
        }

        val glass = SW.GlassFill.compositeOver(SW.Ink)
        val strong = SW.GlassFillStrong.compositeOver(SW.Ink)
        val chip = SW.GlassFill.compositeOver(glass)
        val source = SW.GlassFill.compositeOver(SW.Surface)
        for ((name, bg) in mapOf(
            "Ink" to SW.Ink, "Surface" to SW.Surface, "Elevated" to SW.Elevated,
            "Dialog" to SW.Dialog, "Glass" to glass, "Strong" to strong,
        )) {
            check("Primary/$name", SW.TextPrimary, bg)
            check("Secondary/$name", SW.TextSecondary, bg)
            check("Muted/$name", SW.TextMuted, bg)
            check("VioletSoft/$name", SW.VioletSoft, bg)
            check("Rose/$name", SW.Rose, bg)
            check("Emerald/$name", SW.Emerald, bg)
            check("Amber/$name", SW.Amber, bg)
            check("White/$name", Color.White, bg)
        }
        check("Muted/Kpi", SW.TextMuted, SW.GlassFill.compositeOver(SW.Elevated))
        check("White/Violet", Color.White, SW.Violet)
        check("Primary/Violet", SW.TextPrimary, SW.Violet)
        check("Ink/Emerald", SW.Ink, SW.Emerald)
        check("Emerald/Quality", SW.Emerald, SW.QualityFill)
        check("Rose/Error", SW.Rose, SW.Rose.copy(alpha = 0.10f).compositeOver(SW.Ink))
        check("White/Country", Color.White, SW.Ink80.compositeOver(Color.White))
        check("Secondary/Sources", SW.TextSecondary, SW.Ink80.compositeOver(Color.White))
        check("Faint/Surface", SW.TextFaint, SW.Surface)
        check("Faint/Source", SW.TextFaint, source)
        check("Faint/Strong", SW.TextFaint, strong)
        check("Faint/Poster", SW.TextFaint, SW.Elevated, large = true)
        check("Secondary/Chip", SW.TextSecondary, chip)
        check("Faint/Chip", SW.TextFaint, chip)
        check("White70/Violet", SW.SelectedCount, SW.Violet)
        check("White70/Black", Color.White.copy(alpha = 0.7f), Color.Black)
        check("White85/Glass", Color.White.copy(alpha = 0.85f), glass)
        check("Initials/TV", SW.PlaceholderInitials, SW.PlaceholderFill, large = true)
        // No LOW o fundo das iniciais é o primeiro tom. Nos demais, verificar os dois extremos.
        SW.brandGradients.forEach { tones ->
            tones.forEach { tone ->
                check("Initials/${tone.toArgb().toUInt().toString(16)}", SW.BrandInitials, tone, large = true)
            }
        }

        // Razões em centésimos. Uma correção também exige atualizar a lista e o documento.
        assertEquals(
            mapOf(
                "Muted/Kpi" to 430,
                "Faint/Surface" to 281,
                "Faint/Source" to 235,
                "Faint/Strong" to 225,
                "Faint/Poster" to 261,
                "Faint/Chip" to 202,
                "White70/Violet" to 358,
                "Initials/ff0ea5a4" to 279,
                "Initials/ff14b8a6" to 231,
            ),
            gaps,
        )
    }
}
