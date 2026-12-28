package com.streamworks.android.ui.theme

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.graphics.compositeOver

/**
 * Design system "Cinema OLED" — fiel ao app Electron (.impeccable.md).
 * Camadas dark profundas levemente tingidas de violeta, glass com intenção,
 * violeta neon de assinatura, emerald para saudável/qualidade, rose para erro.
 */
object CinemaColors {
    // Camadas (nunca preto puro — tudo tingido de violeta frio).
    val Ink = Color(0xFF06060B)          // background
    val Surface = Color(0xFF0D0D18)      // superfície base
    val Elevated = Color(0xFF15152A)     // cards elevados
    val GlassFill = Color(0x14FFFFFF)    // preenchimento de vidro (branco α 8%)
    val GlassFillStrong = Color(0x1FFFFFFF)
    val Stroke = Color(0x267C7AE0)       // borda violeta sutil
    val StrokeStrong = Color(0x4D8B7BF5)

    val Dialog = Color(0xFF171529)
    val ShimmerHighlight = Color(0xFF22223E)
    val Ink20 = Color(0x3306060B)
    val Ink40 = Color(0x6606060B)
    val Ink60 = Color(0x9906060B)
    val Ink80 = Color(0xCC06060B)
    val Surface80 = Color(0xCC0D0D18)
    val Surface90 = Color(0xE60D0D18)
    val Surface94 = Color(0xF00D0D18)
    val Surface95 = Color(0xF20D0D18)

    // Acentos.
    val Violet = Color(0xFF7C3AED)
    val VioletSoft = Color(0xFFA78BFA)
    val VioletDeep = Color(0xFF3B1F74)
    val Emerald = Color(0xFF34D399)
    val EmeraldDeep = Color(0xFF065F46)
    val Rose = Color(0xFFFB7185)
    val Amber = Color(0xFFFBBF24)

    // Texto (neutros tingidos de violeta).
    val TextPrimary = Color(0xFFF6F4FF)
    val TextSecondary = Color(0xFFCDC6E8)
    val TextMuted = Color(0xFF8E86B0)
    val TextFaint = Color(0xFF5B5580)
    val SelectedCount = Color.White.copy(alpha = 0.7f)
    val BrandInitials = Color.White.copy(alpha = 0.92f)
    val QualityFill = Emerald.copy(alpha = 0.16f).compositeOver(Ink)

    // Placa do cartão sem logo na TV (ATV-16): neutra, para não disputar a
    // fileira com os logos de verdade. O celular segue com a cor de marca.
    val PlaceholderFill = Elevated
    val PlaceholderInitials = TextMuted

    // Gradientes de fundo para fallback de logo (por marca).
    val brandGradients = listOf(
        listOf(Violet, VioletDeep),
        listOf(Color(0xFF2563EB), Color(0xFF11224F)),
        listOf(Color(0xFF0EA5A4), Color(0xFF0A3B3A)),
        listOf(Color(0xFFDB2777), Color(0xFF59102E)),
        listOf(Color(0xFFEA580C), Color(0xFF5C220A)),
        listOf(Color(0xFF8B5CF6), Color(0xFF1E1B4B)),
        listOf(Color(0xFF14B8A6), Color(0xFF0F2E2B)),
        listOf(Color(0xFFE11D48), Color(0xFF4C0519)),
    )

    fun brandIndex(key: String): Int =
        (key.hashCode().rem(brandGradients.size) + brandGradients.size) % brandGradients.size

    fun brandColors(key: String): List<Color> = brandGradients[brandIndex(key)]

    // Fundo cinematográfico do app.
    /** Fundo do app. Em aparelhos fracos, cor sólida (ver [appBackgroundFor]). */
    val appBackground = Brush.verticalGradient(
        0f to Color(0xFF12102A),
        0.32f to Ink,
        1f to Color(0xFF050509),
    )

    val titleShadow = Shadow(color = Color(0xCC000000), offset = Offset(0f, 2f), blurRadius = 12f)
}
