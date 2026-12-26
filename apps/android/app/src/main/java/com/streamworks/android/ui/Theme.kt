package com.streamworks.android.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.exclude
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding

/**
 * Design system "Cinema OLED" — fiel ao app Electron (.impeccable.md).
 * Camadas dark profundas levemente tingidas de violeta, glass com intenção,
 * violeta neon de assinatura, emerald para saudável/qualidade, rose para erro.
 */
object SW {
    // Camadas (nunca preto puro — tudo tingido de violeta frio).
    val Ink = Color(0xFF06060B)          // background
    val Surface = Color(0xFF0D0D18)      // superfície base
    val Elevated = Color(0xFF15152A)     // cards elevados
    val GlassFill = Color(0x14FFFFFF)    // preenchimento de vidro (branco α 8%)
    val GlassFillStrong = Color(0x1FFFFFFF)
    val Stroke = Color(0x267C7AE0)       // borda violeta sutil
    val StrokeStrong = Color(0x4D8B7BF5)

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

    // Placa do cartão sem logo na TV (ATV-16): neutra, para não disputar a
    // fileira com os logos de verdade. O celular segue com a cor de marca.
    val PlaceholderFill = Elevated
    val PlaceholderInitials = TextMuted

    // Gradientes de fundo para fallback de logo (por marca).
    val brandGradients = listOf(
        listOf(Color(0xFF7C3AED), Color(0xFF3B1F74)),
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

/** Superfície de vidro: preenchimento translúcido + borda violeta sutil. */
fun Modifier.glassSurface(
    radius: Int = 18,
    strong: Boolean = false,
): Modifier = this
    .background(
        if (strong) SW.GlassFillStrong else SW.GlassFill,
        RoundedCornerShape(radius.dp),
    )
    .border(
        BorderStroke(1.dp, if (strong) SW.StrokeStrong else SW.Stroke),
        RoundedCornerShape(radius.dp),
    )

/** Glow neon sutil atrás de um elemento (elevação por brilho, não drop-shadow). */
fun Modifier.neonGlow(color: Color = SW.Violet, radius: Int = 22, alpha: Float = 0.45f): Modifier =
    this.drawBehind {
        drawRoundRect(
            brush = Brush.radialGradient(
                colors = listOf(color.copy(alpha = alpha), Color.Transparent),
                center = Offset(size.width / 2f, size.height / 2f),
                radius = size.maxDimension * 0.75f,
            ),
            cornerRadius = androidx.compose.ui.geometry.CornerRadius(radius.dp.toPx()),
        )
    }

@Composable
fun StreamworksTheme(content: @Composable () -> Unit) {
    val colors = darkColorScheme(
        background = SW.Ink,
        surface = SW.Surface,
        surfaceVariant = SW.Elevated,
        primary = SW.Violet,
        secondary = SW.Emerald,
        error = SW.Rose,
        onBackground = SW.TextPrimary,
        onSurface = SW.TextPrimary,
        onPrimary = SW.TextPrimary,
        onSecondary = SW.Ink,
        outline = SW.StrokeStrong,
    )
    MaterialTheme(
        colorScheme = colors,
        typography = streamworksTypography(),
        content = content,
    )
}

/**
 * Barras do sistema + recorte da câmera. `systemBarsPadding` ignora o notch:
 * em paisagem o furo da câmera cobria o começo dos títulos.
 */
fun Modifier.safeAreaPadding(): Modifier = this.composed {
    val insets = windowInsetsPadding(
        androidx.compose.foundation.layout.WindowInsets.safeDrawing
            .exclude(androidx.compose.foundation.layout.WindowInsets.ime),
    )
    // TV (ATV-05): margem de overscan das diretrizes 10-foot. Muitas TVs
    // cortam as bordas do quadro, e a caixa não informa inset nenhum.
    if (LocalFormFactor.current == FormFactor.TV) {
        insets.padding(horizontal = TV_OVERSCAN_HORIZONTAL, vertical = TV_OVERSCAN_VERTICAL)
    } else {
        insets
    }
}

/** Área segura da TV: 48 dp nas laterais, 27 dp em cima e embaixo (5% de 960×540). */
val TV_OVERSCAN_HORIZONTAL = 48.dp
val TV_OVERSCAN_VERTICAL = 27.dp

/** Mesmo bitmap do `BrandMark` do Hub (icons/icon-512.png). */
@Composable
fun BrandMark(size: androidx.compose.ui.unit.Dp, modifier: Modifier = Modifier) {
    androidx.compose.foundation.Image(
        painter = androidx.compose.ui.res.painterResource(com.streamworks.android.R.drawable.brand_mark),
        contentDescription = null,
        modifier = modifier
            .size(size)
            .clip(RoundedCornerShape(size * 0.26f)),
    )
}

/**
 * Pintura barata para GPU fraca (tier `LOW`). Na caixa MXQ (Mali-400), um
 * quadro da tela inicial levava 22 ms só na GPU (p50; meta de 16,7 ms) e todos
 * os quadros da rolagem atrasavam. Degradês são calculados por pixel na GPU;
 * no LOW eles viram cor sólida: o fundo do app, o véu dos cartões, o fundo
 * das iniciais e o fundo do herói. No celular nada muda.
 */
@Composable
fun Modifier.appBackground(): Modifier =
    if (LocalDeviceProfile.current.richBackdrop) background(SW.appBackground) else background(SW.Ink)


// Base 10-foot. A densidade local escala dp e sp juntos, mantendo fontScale.
internal val TV_RAIL_ICON = 48.dp
internal val TV_RAIL_OPEN = 192.dp
internal fun tvScale(widthDp: Float): Float = (widthDp / 960f).coerceIn(0.75f, 2f)
